# The runner passes the same pinned nixpkgs as the accepted Centaur GTK build.
{ pkgs, bundle }:
let
  arm = pkgs.stdenv.hostPlatform.system == "aarch64-linux";
  arch = if arm then "arm64" else "x64";
  omp = pkgs.fetchurl {
    url = "https://github.com/can1357/oh-my-pi/releases/download/v19.3.0/omp-linux-${arch}";
    sha256 = if arm then "4cd48a025a55673ea93d9d041697eed52d8805822a856b50b8e7d0261ed8a7a5" else "426c08121237d300912ae86359bc3d5c56feb52e0b8b2159d7ec782468faed96";
  };
  pi = pkgs.fetchurl {
    url = "https://github.com/earendil-works/pi/releases/download/v1.7.0/pi-linux-${arch}.tar.gz";
    sha256 = if arm then "cd209cfc90fb94fb4b00ccd785a8d64a4a154f924e52f88febeb6cf36d5c9a24" else "42f7ed67e83f727fe51dd2746d50dc45c7d1784159a9518296a282402ac68f4a";
  };
  elfFix = pkgs.fetchurl {
    url = "https://raw.githubusercontent.com/can1357/oh-my-pi/828ffec8b1250c7da95df78d6ce27857ae9a8df7/scripts/fix-dt-verdef.ts";
    sha256 = "f68c40b94567d5b6488702d6a64258c96f2ca56608e623f379af45760f104da4";
  };
  repack = name: install: pkgs.runCommand "centaur-study-${name}" {} ''
    mkdir -p "$out/bin"
    ${install}
    target="$out/bin/${name}"
    ${pkgs.patchelf}/bin/patchelf --set-interpreter '${pkgs.stdenv.cc.bintools.dynamicLinker}' \
      --add-needed libstdc++.so.6 --set-rpath '${pkgs.lib.makeLibraryPath [pkgs.stdenv.cc.cc.lib pkgs.glibc]}' "$target"
    cp ${elfFix} fix.ts
    ${pkgs.nodejs_24}/bin/node fix.ts "$target"
  '';
in {
  omp = repack "omp" ''install -m 755 ${omp} "$out/bin/omp"'';
  pi = repack "pi" ''tar -xzf ${pi} --strip-components=1 -C "$out/bin"'';
  adapter = pkgs.runCommand "centaur-study-pi-ai" {} ''
    mkdir -p "$out/bin"
    cp ${bundle} "$out/adapter.mjs"
    cat > "$out/bin/adapter" <<SCRIPT
    #!${pkgs.runtimeShell}
    exec ${pkgs.nodejs_24}/bin/node "$out/adapter.mjs" "\$@"
    SCRIPT
    chmod +x "$out/bin/adapter"
  '';
  desktop = pkgs.buildEnv {
    name = "study-gnome-userland";
    paths = [pkgs.glibc pkgs.bashInteractive pkgs.coreutils pkgs.systemd pkgs.gnome-shell pkgs.networkmanager];
    ignoreCollisions = true;
  };
}
