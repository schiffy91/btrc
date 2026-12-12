{ pkgs, defaultShell }:
pkgs.mkShell (defaultShell // {
  packages = defaultShell.packages ++ [
    pkgs.webkitgtk_6_0.dev
    pkgs.gtk4.dev
    pkgs.glib.dev
    pkgs.libxkbcommon.dev
    pkgs.wayland-protocols
    pkgs.wayland-scanner
    # The Linux toolkit modules (src/stdlib/UI/Native/Toolkits): GTK 4 with
    # libadwaita, and Qt 6 Widgets with its Wayland platform plugin.
    pkgs.libadwaita.dev
    pkgs.wayland.dev
    pkgs.qt6.qtbase
    pkgs.qt6.qtwayland
  ];
  BTRC_GSETTINGS_SCHEMAS = "${pkgs.gtk4}/share/gsettings-schemas/${pkgs.gtk4.name}/glib-2.0/schemas";
})
