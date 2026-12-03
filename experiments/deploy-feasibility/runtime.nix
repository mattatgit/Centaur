# Only reviewed, public runner inputs enter the Nix store. Private releases stay in XDG data.
{ pkgs, bundle ? ../../gtk4/embedding/bundle.py }:
let
  python = pkgs.python3.withPackages (p: [ p.pygobject3 p.pycairo ]);
  fonts = pkgs.runCommandNoCC "standalone-inter-fonts" {} ''
    mkdir -p "$out/share/fonts"
    cp -r ${../../assets/fonts/inter} ${../../assets/fonts/inter-tight} "$out/share/fonts/"
  '';
in pkgs.stdenvNoCC.mkDerivation {
  pname = "centaur-standalone-gtk4";
  version = "1";
  dontUnpack = true;
  nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
  buildInputs = [ pkgs.gtk4 pkgs.librsvg ];
  dontWrapGApps = true;
  installPhase = ''
    mkdir -p "$out/bin" "$out/libexec"
    cp ${bundle} "$out/libexec/bundle.py"
    cp ${./window.py} "$out/libexec/window.py"
    cp ${./launch.py} "$out/bin/standalone-launch"
    substituteInPlace "$out/bin/standalone-launch" \
      --replace-fail '@python@' '${pkgs.python3}/bin/python3' \
      --replace-fail '@bwrap@' '${pkgs.bubblewrap}/bin/bwrap' \
      --replace-fail '@worker@' "$out/libexec/worker"
    chmod +x "$out/bin/standalone-launch"
  '';
  preFixup = ''
    makeWrapper ${python}/bin/python3 "$out/libexec/worker" \
      "''${gappsWrapperArgs[@]}" --add-flags "$out/libexec/window.py" \
      --set FONTCONFIG_FILE ${pkgs.makeFontsConf { fontDirectories = [ fonts pkgs.dejavu_fonts ]; }}
  '';
}
