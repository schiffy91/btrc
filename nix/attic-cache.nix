# Declarative Attic Nix binary cache module (Hetzner CAX31 + Cloudflare R2).
#
# Usage on the cache host (NixOS):
#   imports = [ ./attic-cache.nix ];
#   services.btrcAtticCache = {
#     enable = true;
#     domain = "cache.btrc.dev";
#     r2Endpoint = "https://<ACCOUNT_ID>.r2.cloudflarestorage.com";
#     r2Bucket = "btrc-nix-cache";
#     credentialsFile = "/run/secrets/atticd.env";
#   };
#
# Required environment variables inside credentialsFile (mode 0600, root-only):
#   ATTIC_SERVER_TOKEN_RS256_SECRET_BASE64=...   # `openssl genrsa -traditional 4096 | base64 -w0`
#   AWS_ACCESS_KEY_ID=...                        # Cloudflare R2 API token access key
#   AWS_SECRET_ACCESS_KEY=...                    # Cloudflare R2 API token secret key
#
# Client machines (FRACTAL-NORTH, STEAM-DECK-OLED, macOS M1 Max):
#   nix.settings = {
#     extra-substituters = [ "https://cache.btrc.dev/btrc" ];
#     extra-trusted-public-keys = [ "<ATTIC_CACHE_PUBLIC_KEY>" ];
#   };
#
# GitHub Actions repository configuration (Settings -> Secrets and variables):
#   Variables:
#     BTRC_CACHE_URL        = "https://cache.btrc.dev/btrc"
#     BTRC_CACHE_PUBLIC_KEY = "<ATTIC_CACHE_PUBLIC_KEY>"
#     BTRC_ATTIC_CACHE      = "btrc"
#   Secrets:
#     ATTIC_TOKEN           = "<atticadm make-token ...>"
{ config, lib, pkgs, ... }:

let
  cfg = config.services.btrcAtticCache;
  clientCfg = config.services.btrcAtticClient;
in
{
  options.services.btrcAtticClient = {
    enable = lib.mkEnableOption "btrc Attic Nix binary cache client substituter";

    cacheUrl = lib.mkOption {
      type = lib.types.str;
      default = "https://cache.btrc.dev/btrc";
      description = "Attic substituter URL (for example https://cache.btrc.dev/btrc).";
    };

    publicKey = lib.mkOption {
      type = lib.types.str;
      description = "Nix signing public key printed by `attic cache info btrc`.";
    };
  };

  options.services.btrcAtticCache = {
    enable = lib.mkEnableOption "btrc self-hosted Attic Nix binary cache";

    domain = lib.mkOption {
      type = lib.types.str;
      default = "cache.btrc.dev";
      description = "Public HTTPS hostname served by Caddy in front of atticd.";
    };

    listenAddress = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1:8080";
      description = "Loopback address for atticd behind the reverse proxy.";
    };

    r2Endpoint = lib.mkOption {
      type = lib.types.str;
      description = "Cloudflare R2 S3-compatible endpoint URL.";
    };

    r2Bucket = lib.mkOption {
      type = lib.types.str;
      default = "btrc-nix-cache";
      description = "Cloudflare R2 bucket holding deduplicated NAR chunks.";
    };

    credentialsFile = lib.mkOption {
      type = lib.types.path;
      default = "/run/secrets/atticd.env";
      description = "Root-readable env file with ATTIC_SERVER_TOKEN_RS256_SECRET_BASE64 and AWS_* R2 keys.";
    };

    retentionPeriod = lib.mkOption {
      type = lib.types.str;
      default = "90 days";
      description = "Garbage-collection retention horizon for unreferenced cache paths.";
    };
  };

  config = lib.mkMerge [
    (lib.mkIf clientCfg.enable {
      nix.settings = {
        extra-substituters = [ clientCfg.cacheUrl ];
        extra-trusted-public-keys = [ clientCfg.publicKey ];
      };
    })
    (lib.mkIf cfg.enable {
      services.atticd = {
        enable = true;
        environmentFile = cfg.credentialsFile;
        settings = {
          listen = cfg.listenAddress;
          api-endpoint = "https://${cfg.domain}/";
          database.url = "sqlite:///var/lib/atticd/server.db?mode=rwc";
          storage = {
            type = "s3";
            region = "auto";
            bucket = cfg.r2Bucket;
            endpoint = cfg.r2Endpoint;
          };
          chunking = {
            nar-size-threshold = 65536;
            min-size = 16384;
            avg-size = 65536;
            max-size = 262144;
          };
          compression = {
            type = "zstd";
            level = 8;
          };
          garbage-collection = {
            interval = "12 hours";
            default-retention-period = cfg.retentionPeriod;
          };
        };
      };

      services.caddy = {
        enable = true;
        virtualHosts."${cfg.domain}".extraConfig = ''
          reverse_proxy ${cfg.listenAddress}
        '';
      };

      networking.firewall.allowedTCPPorts = [ 80 443 ];
    })
  ];
}
