# Only reviewed, public runner inputs enter the Nix store. Private releases stay in XDG data.
{ pkgs, bundle ? ../gtk4/embedding/bundle.py, worker ? ../gtk4/standalone/window.py }:
let
  python = pkgs.python3.withPackages (p: [ p.pygobject3 p.pycairo ]);
  fonts = pkgs.runCommandNoCC "standalone-inter-fonts" {} ''
    mkdir -p "$out/share/fonts"
    cp -r ${../assets/fonts/inter} ${../assets/fonts/inter-tight} "$out/share/fonts/"
  '';
in pkgs.stdenvNoCC.mkDerivation {
  pname = "centaur-standalone-gtk4";
  version = "1.1";
  dontUnpack = true;
  nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
  buildInputs = [ pkgs.gtk4 pkgs.librsvg ];
  dontWrapGApps = true;
  installPhase = ''
    mkdir -p "$out/bin" "$out/libexec"
    cp ${bundle} "$out/libexec/bundle.py"
    substitute ${../gtk4/standalone/file_portal.py} "$out/libexec/file_portal.py" \
      --replace-fail '@dbus@' '${pkgs.dbus}/bin/dbus-daemon'
    cp ${../gtk4/standalone/documents.py} "$out/libexec/documents.py"
    cp ${worker} "$out/libexec/window.py"
    cp ${../gtk4/standalone/launch.py} "$out/bin/standalone-launch"
    substituteInPlace "$out/bin/standalone-launch" \
      --replace-fail '@python@' '${python}/bin/python3' \
      --replace-fail '@libexec@' "$out/libexec" \
      --replace-fail '@bwrap@' '${pkgs.bubblewrap}/bin/bwrap' \
      --replace-fail '@worker@' "$out/libexec/worker"
    chmod +x "$out/bin/standalone-launch"
  '';
  preFixup = ''
    wrapGApp "$out/bin/standalone-launch"
    makeWrapper ${python}/bin/python3 "$out/libexec/worker" \
      "''${gappsWrapperArgs[@]}" --add-flags "$out/libexec/window.py" \
      --set FONTCONFIG_FILE ${pkgs.makeFontsConf { fontDirectories = [ fonts pkgs.dejavu_fonts ]; }}
  '';
}
