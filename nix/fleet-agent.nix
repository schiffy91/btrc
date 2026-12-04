# Declarative NixOS module for the cross-platform btrc/SVM/app fleet agent.
# Advertises verified hardware capabilities over Tailscale, enforces minimum
# free-disk and hardware lock leases, and runs sandbox or ephemeral SVM VM jobs.
{ config, lib, pkgs, ... }:

let
  cfg = config.services.btrcFleetAgent;
in
{
  options.services.btrcFleetAgent = {
    enable = lib.mkEnableOption "btrc declarative capability-based CI fleet agent";

    nodeName = lib.mkOption {
      type = lib.types.str;
      default = config.networking.hostName;
      description = "Logical fleet node name (for example FRACTAL-NORTH or STEAM-DECK-OLED).";
    };

    tier = lib.mkOption {
      type = lib.types.enum [ "owned" "hetzner" "cloud-burst" ];
      default = "owned";
      description = "Cost/trust tier used by ci-local v2 for scheduling and untrusted-PR isolation.";
    };

    trustedOwner = lib.mkOption {
      type = lib.types.str;
      default = "schiffy91";
      description = "Only commits authored or approved by this GitHub owner may execute on owned nodes.";
    };

    capabilities = lib.mkOption {
      type = lib.types.attrsOf (lib.types.listOf lib.types.str);
      default = {
        os = [ "linux" ];
        arch = [ "x86_64" ];
        isolation = [ "sandbox" ];
      };
      description = "Verified hardware and software capability tags advertised by this agent.";
    };

    locks = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [];
      example = [ "gpu:nvidia" "display:wayland" ];
      description = "Exclusive hardware lock slots managed locally by this agent.";
    };

    minFreeDiskGiB = lib.mkOption {
      type = lib.types.int;
      default = 80;
      description = "Refuse new jobs whenever free disk space falls below this threshold.";
    };

    stateDir = lib.mkOption {
      type = lib.types.str;
      default = "/var/lib/btrc-fleet-agent";
      description = "Directory holding pass receipts, lock leases, and ephemeral VM overlays.";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.etc."btrc-fleet/node.json".text = builtins.toJSON {
      schema = 2;
      name = cfg.nodeName;
      tier = cfg.tier;
      trustedOwner = cfg.trustedOwner;
      capabilities = cfg.capabilities;
      locks = cfg.locks;
      minFreeDiskGiB = cfg.minFreeDiskGiB;
      stateDir = cfg.stateDir;
    };

    systemd.tmpfiles.rules = [
      "d ${cfg.stateDir} 0750 root wheel -"
      "d ${cfg.stateDir}/locks 0750 root wheel -"
      "d ${cfg.stateDir}/overlays 0750 root wheel -"
      "d ${cfg.stateDir}/receipts 0750 root wheel -"
    ];
  };
}
