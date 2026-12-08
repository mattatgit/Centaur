{ pkgs }:
let
  fonts = pkgs.runCommandNoCC "standalone-inter-fonts" {} ''
    mkdir -p "$out/share/fonts"
    cp -r ${../assets/fonts/inter} ${../assets/fonts/inter-tight} "$out/share/fonts/"
  '';
in pkgs.makeFontsConf { fontDirectories = [ fonts pkgs.dejavu_fonts ]; }
