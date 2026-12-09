{ pkgs, buildId, services ? null, sourceTimestamp ? 0, updaterFixture ? false }:
let
  releaseVersion = if updaterFixture then "0.4.0" else
    pkgs.lib.removeSuffix "\n" (builtins.readFile ../gtk4/embedding/release-version);
  importSandbox = if pkgs.stdenv.hostPlatform.system == "aarch64-linux"
    then import ./import-sandbox.nix { inherit pkgs; }
    else null;
  standalone = import ./standalone-runtime.nix { inherit pkgs; };
  draftRuntime = import ./standalone-runtime.nix {
    inherit pkgs;
    worker = pkgs.writeText "centaur-validate-draft.py" ''
      import sys
      from pathlib import Path
      if sys.argv[1:2] != ["validate"]:
          sys.exit(1)
      sys.path.insert(0, '${../gtk4/embedding}')
      from runner import check
      sys.exit(check(Path("/app/App.gtk.json")))
    '';
  };
  privateRuntime = runtime: let
    closure = pkgs.closureInfo { rootPaths = [ runtime ]; };
  in pkgs.writeShellScriptBin "standalone-launch" ''
    exec ${pkgs.python3}/bin/python3 -I ${../gtk4/embedding/private_runtime.py} \
      ${pkgs.bubblewrap}/bin/bwrap ${runtime}/libexec/worker ${closure}/store-paths "$@"
  '';
  renderRuntime = privateRuntime (import ./standalone-runtime.nix {
    inherit pkgs;
    worker = ../scripts/controlled-tools/render_worker.py;
  });
  inspectionRuntime = privateRuntime (import ./standalone-runtime.nix {
    inherit pkgs;
    worker = ../gtk4/embedding/draft_window.py;
  });
  captureObserver = pkgs.writeShellScriptBin "standalone-launch" ''
    exec ${pkgs.python3.withPackages (p: [ p.pillow p.python-xlib ])}/bin/python3 -I ${../gtk4/embedding/draft_capture.py} \
      ${../gtk4/embedding} ${pkgs.xorg-server}/bin/Xvfb ${inspectionRuntime} "$@"
  '';
  precisionProbe = pkgs.writeShellScriptBin "centaur-fixture-render" ''
    export XDG_RUNTIME_DIR=/run/user/$(${pkgs.coreutils}/bin/id -u)
    export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
    exec ${pkgs.systemd}/bin/systemd-run --user --scope --collect --quiet \
      -p MemoryMax=768M -p TasksMax=96 -p CPUQuota=100% -p RuntimeMaxSec=20s \
      ${pkgs.python3.withPackages (p: [ p.pillow p.python-xlib ])}/bin/python3 -I ${../scripts/controlled-tools/render_probe.py} \
      --modules ${../gtk4/embedding} --runtime ${renderRuntime} --xvfb ${pkgs.xorg-server}/bin/Xvfb \
      --xdotool ${pkgs.xdotool}/bin/xdotool "$@"
  '';
  draftChecker = pkgs.writeTextFile {
    name = "centaur-private-draft-check";
    executable = true;
    destination = "/bin/centaur-check-draft";
    checkPhase = ''
      mkdir -p "$out/share/centaur"
      cp ${./private-frame-settings.yml} "$out/share/centaur/private-frame-settings.yml"
    '';

    text = ''
      #!${pkgs.python3}/bin/python3 -I
      import os, select, subprocess, sys, uuid
      from pathlib import Path
      sys.path.insert(0, '${../gtk4/embedding}')
      from deploy_install import NativeCheckError, validate
      config = {'systemdRun': '${pkgs.systemd}/bin/systemd-run', 'systemctl': '${pkgs.systemd}/bin/systemctl',
                'privateDisplay': ['${pkgs.python3}/bin/python3', '-I', '${../gtk4/embedding/private_display.py}',
                                   '${pkgs.xorg-server}/bin/Xvfb'], 'runtime': '${privateRuntime draftRuntime}',
                'validationPath': '${pkgs.lib.makeBinPath [ pkgs.coreutils pkgs.xauth pkgs.xorg-server pkgs.util-linux ]}'}
      if len(sys.argv) == 3 and sys.argv[2] == "--capture":
          config.update(privateDisplay=[], runtime='${captureObserver}', stopScope=True)
      elif len(sys.argv) != 2:
          sys.exit(2)
      try:
          validate(config, 'org.centaur.App' + uuid.uuid4().hex, Path(sys.argv[1]).resolve(strict=True),
                   cancelled=lambda: bool(select.select([0], [], [], 0)[0]),
                   worker_stdout=sys.stdout if config.get('stopScope') else subprocess.DEVNULL)
      except NativeCheckError as error:
          sys.exit(error.code if error.code in (21, 22, 23, 24, 25, 26) else 1)
      except (InterruptedError, OSError, ValueError, TimeoutError):
          sys.exit(1)
    '';
  };
  runtimeHash = pkgs.runCommand "centaur-native-runtime-nar-hash" {} ''
    ${pkgs.nix}/bin/nix --extra-experimental-features nix-command hash path ${standalone} > "$out"
  '';
  python = pkgs.python3.withPackages (p: [ p.pygobject3 p.pycairo p.pillow ]);
  fontConfig = import ./gtk-fonts.nix { inherit pkgs; };
  casilda = pkgs.casilda.overrideAttrs (old: {
    version = "1.6.0-centaur4";
    src = pkgs.fetchzip {
      url = "https://gitlab.gnome.org/jpu/casilda/-/archive/1.6.0/casilda-1.6.0.tar.gz";
      hash = "sha256-1Iq0RKte56gg69MRlEhfu5aWc+Vl7HgopS7RGIrf59w=";
    };
    buildInputs = old.buildInputs ++ [ pkgs.libdrm pkgs.pixman pkgs.libx11 pkgs.libxcb ];
    patches = (old.patches or [ ]) ++ [
      (builtins.toFile "casilda-initial-keymap.patch"
        (builtins.readFile ./patches/casilda-initial-keymap.patch))
      (builtins.toFile "casilda-key-event-state.patch"
        (builtins.readFile ./patches/casilda-key-event-state.patch))
      (builtins.toFile "casilda-pointer-grab.patch"
        (builtins.readFile ./patches/casilda-pointer-grab.patch))
      (builtins.toFile "casilda-window-shadow.patch"
        (builtins.readFile ./patches/casilda-window-shadow.patch))
    ];
  });
in pkgs.stdenvNoCC.mkDerivation {
  pname = if services == null then "centaur-gtk4-embedding-test" else "centaur-gtk4-preview";
  version = if services == null then "0.1.0" else releaseVersion;
  src = ../gtk4/embedding;
  nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection pkgs.librsvg pkgs.desktop-file-utils ];
  buildInputs = [ pkgs.gtk4 pkgs.librsvg casilda ];
  dontBuild = true;
  installPhase = ''
    runHook preInstall
    mkdir -p "$out/bin" "$out/share/centaur-gtk4-test"
    cp *.py *.css "$out/share/centaur-gtk4-test/"
    echo ${pkgs.lib.escapeShellArg releaseVersion} > "$out/share/centaur-gtk4-test/release-version"
    substituteInPlace "$out/share/centaur-gtk4-test/agent_install.py" \
      --replace-fail "OPENSSL = 'openssl'" "OPENSSL = '${pkgs.openssl}/bin/openssl'"
    cp ${../templates/App.gtk.json} "$out/share/centaur-gtk4-test/sample-app.gtk.json"
    cp ${../tests/test_gtk4_agent_setup_ui.py} "$out/share/centaur-gtk4-test/test_gtk4_agent_setup_ui.py"
    mkdir -p "$out/share/centaur-gtk4-test/assets"
    cp ${../assets/dialogue}/*.svg ${../assets/dialogue}/*.png "$out/share/centaur-gtk4-test/assets/"
    cp ${../assets/figma}/*.svg "$out/share/centaur-gtk4-test/assets/"
    cp -r ${../assets/figma/composer} "$out/share/centaur-gtk4-test/assets/composer"
    cp -r ${../assets/figma/deploy} "$out/share/centaur-gtk4-test/assets/deploy"
    cp -r ${../assets/figma/v2} "$out/share/centaur-gtk4-test/assets/v2"
    cp ${../assets/dialogue/LICENSE} "$out/share/centaur-gtk4-test/Dialogue-LICENSE"
    cp ${../assets/branding/Centaur_mono.svg} "$out/share/centaur-gtk4-test/assets/centaur.svg"
    cp ${casilda.src}/COPYING "$out/share/centaur-gtk4-test/Casilda-COPYING"
    for entry in test check; do
      module=host
      if [ "$entry" = check ]; then module=check; fi
      cat > "$out/bin/centaur-gtk4-$entry" <<EOF
    #!${python}/bin/python3
    import sys
    sys.path.insert(0, "$out/share/centaur-gtk4-test")
    from $module import main
    raise SystemExit(main())
    EOF
      chmod +x "$out/bin/centaur-gtk4-$entry"
    done
    ${pkgs.lib.optionalString (services != null) ''
      cp ${pkgs.writeText "centaur-runtime-components.json" (builtins.toJSON { inherit buildId; services = services.outPath; })} "$out/share/centaur-gtk4-test/runtime-components.json"
      mkdir -p "$out/share/applications" "$out/share/icons/hicolor/scalable/apps"
      cp ${pkgs.hicolor-icon-theme}/share/icons/hicolor/index.theme "$out/share/icons/hicolor/"
      cp ${../assets/branding/Centaur_mono.svg} "$out/share/icons/hicolor/scalable/apps/org.centaur.Gtk4-symbolic.svg"
      ${if updaterFixture then ''
        cp ${../packaging/centaur-app.svg} "$out/share/icons/hicolor/scalable/apps/org.centaur.Gtk4.svg"
        for size in 16 24 32 48 64 128 256 512; do
          mkdir -p "$out/share/icons/hicolor/''${size}x''${size}/apps"
          rsvg-convert --width "$size" --height "$size" ${../packaging/centaur-app.svg} \
            --output "$out/share/icons/hicolor/''${size}x''${size}/apps/org.centaur.Gtk4.png"
        done
      '' else ''
        ${python}/bin/python3 - ${../assets/branding/Centaur_App_Icon.png} "$out/share/icons/hicolor" <<'PY'
from pathlib import Path
from shutil import copyfile
from sys import argv
from PIL import Image

source, root = map(Path, argv[1:])
with Image.open(source) as original:
    for size in (16, 24, 32, 48, 64, 96, 128, 256, 512, 1024):
        destination = root / f'{size}x{size}' / 'apps' / 'org.centaur.Gtk4.png'
        destination.parent.mkdir(parents=True, exist_ok=True)
        if original.size == (size, size):
            copyfile(source, destination)
        else:
            original.resize((size, size), Image.Resampling.LANCZOS).save(destination)
PY
      ''}
      substitute ${./gtk4-centaur.desktop} "$out/share/applications/org.centaur.Gtk4.desktop" --subst-var out
      desktop-file-validate "$out/share/applications/org.centaur.Gtk4.desktop"
      ${python}/bin/python3 -c 'from PIL import Image; import sys; Image.open(sys.argv[1]).resize((256,256), Image.Resampling.LANCZOS).save(sys.argv[2])' \
        "$out/share/centaur-gtk4-test/assets/v2/dc3c7.png" "$out/share/centaur-gtk4-test/deploy-default.png"
      install -m 0644 ${pkgs.writeText "deploy-runtime-v1.json" (builtins.toJSON {
        version = 1;
        abi = "centaur-standalone-gtk4-1";
        system = pkgs.stdenv.hostPlatform.system;
        runtime = builtins.unsafeDiscardStringContext (toString standalone);
        cache = "https://mattatgit-centaur.cachix.org";
        cacheKey = "mattatgit-centaur.cachix.org-1:ouvsfGud6lFrvNNxpE1S5yGkNFm9J2WKtnIm38OSQ58=";
        openssl = "${pkgs.openssl}/bin/openssl";
        xvfb = "${pkgs.xvfb-run}/bin/xvfb-run";
        validationPath = pkgs.lib.makeBinPath [ pkgs.coreutils pkgs.xauth pkgs.xorg-server pkgs.util-linux ];
      })} "$out/share/centaur-gtk4-test/deploy-runtime-v1.json"
      ${python}/bin/python3 -c 'import json, pathlib, sys; p=pathlib.Path(sys.argv[1]); m=json.loads(p.read_bytes()); m["narHash"]=pathlib.Path(sys.argv[2]).read_text().strip(); p.write_text(json.dumps(m))' \
        "$out/share/centaur-gtk4-test/deploy-runtime-v1.json" ${runtimeHash}
      for entry in centaur-deploy-broker centaur-gtk4 centaur-gtk4-preview centaur-gtk4-integration-check centaur-gtk4-update centaur-gtk4-updater-check centaur-gtk4-import; do
        case "$entry" in
          centaur-deploy-broker) module=deploy_broker ;;
          centaur-gtk4) module=shell ;;
          centaur-gtk4-preview) module=runner ;;
          centaur-gtk4-integration-check) module=integration_check ;;
          centaur-gtk4-update) module=updater ;;
          centaur-gtk4-updater-check) module=updater_check ;;
          centaur-gtk4-import) module=source_import ;;
        esac
        cat > "$out/bin/$entry" <<EOF
      #!${python}/bin/python3
      import sys
      sys.path.insert(0, "$out/share/centaur-gtk4-test")
      ${pkgs.lib.optionalString updaterFixture ''
      import os, updater
      updater.FIXTURE_FEED = os.environ["CENTAUR_UPDATER_FIXTURE_FEED"]
      ''}
      from $module import main
      raise SystemExit(main())
      EOF
        chmod +x "$out/bin/$entry"
      done
      ln -s ${services}/bin/centaur-host "$out/bin/centaur-host"
      ln -s ${services}/bin/centaur-gtk4-bridge "$out/bin/centaur-gtk4-bridge"
      ln -s ${services}/bin/centaur-network "$out/bin/centaur-network"
    ''}
    runHook postInstall
  '';
  preFixup = ''
    gappsWrapperArgs+=(--set FONTCONFIG_FILE ${fontConfig})
    ${pkgs.lib.optionalString (services != null) ''
      gappsWrapperArgs+=(--set CENTAUR_GTK_BRIDGE ${services}/bin/centaur-gtk4-bridge)
      gappsWrapperArgs+=(--set CENTAUR_HOST ${services}/bin/centaur-host)
      gappsWrapperArgs+=(--set CENTAUR_GTK_HOST ${services}/bin/centaur-host)
      gappsWrapperArgs+=(--set CENTAUR_GTK_RUNNER "$out/bin/centaur-gtk4-preview")
      ${if importSandbox == null then ''
        gappsWrapperArgs+=(--unset CENTAUR_IMPORT_SANDBOX)
      '' else ''
        gappsWrapperArgs+=(--set CENTAUR_IMPORT_SANDBOX ${importSandbox}/bin/centaur-import-sandbox)
      ''}
      gappsWrapperArgs+=(--set CENTAUR_DEPLOY_BROKER "$out/bin/centaur-deploy-broker")
      gappsWrapperArgs+=(--set CENTAUR_GTK_IMPORT_TOOL "$out/bin/centaur-gtk4-import")
      gappsWrapperArgs+=(--prefix PATH : ${pkgs.lib.makeBinPath [ pkgs.git pkgs.desktop-file-utils ]})
      gappsWrapperArgs+=(--set CENTAUR_GTK_PACKAGE "$out")
      gappsWrapperArgs+=(--set CENTAUR_GTK4_SOURCE_TIME ${toString sourceTimestamp})
    ''}
    gappsWrapperArgs+=(--set CENTAUR_GTK4_BUILD_ID ${pkgs.lib.escapeShellArg buildId})
    gappsWrapperArgs+=(--set CENTAUR_GTK4_CASILDA_VERSION ${casilda.version})
  '';
  passthru = {
    inherit python services importSandbox standalone draftChecker precisionProbe;
    inspectionView = pkgs.stdenvNoCC.mkDerivation {
      name = "centaur-inspection-activity-view";
      dontUnpack = true;
      nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
      buildInputs = [ pkgs.gtk4 pkgs.librsvg casilda ];
      preFixup = ''gappsWrapperArgs+=(--set FONTCONFIG_FILE ${fontConfig})'';
      installPhase = ''
        mkdir -p "$out/bin"
        cat >"$out/bin/centaur-inspection-view" <<'EOF'
        #!${pkgs.runtimeShell}
        if [ "$1" = "--private-display" ]; then
          shift
          exec ${pkgs.xvfb-run}/bin/xvfb-run -a -s '-screen 0 1440x1024x24 -nolisten tcp' \
            ${pkgs.dbus}/bin/dbus-run-session -- ${pkgs.coreutils}/bin/env GDK_BACKEND=x11 GTK_A11Y=none "$0" "$@"
        fi
        if [ "$1" = "--embedded-font-check" ]; then
          shift
          exec ${python}/bin/python3 -I ${../scripts/controlled-tools}/embedded_font_view.py "$@"
        fi
        if [ "$1" = "--canvas" ]; then
          export CENTAUR_TEST_XDOTOOL=${pkgs.xdotool}/bin/xdotool
          shift
          export CENTAUR_GTK_PACKAGE="$1" CENTAUR_GTK_BRIDGE="$1/bin/centaur-gtk4-bridge"
          exec ${python}/bin/python3 -I ${../scripts/controlled-tools}/canvas_view.py "$@"
        fi
        export CENTAUR_GTK_PACKAGE="$1" CENTAUR_GTK_BRIDGE="$1/bin/centaur-gtk4-bridge"
        exec ${python}/bin/python3 -I ${../scripts/controlled-tools}/inspection_view.py "$@"
        EOF
        chmod +x "$out/bin/centaur-inspection-view"
      '';
    };
    refinementPython = pkgs.python3.withPackages (p: [ p.pillow p.tinycss2 ]);
    refinementCheck = pkgs.writeShellScriptBin "centaur-refinement-check" ''
      export PATH="${pkgs.lib.makeBinPath [ pkgs.coreutils pkgs.xauth pkgs.xorg-server pkgs.util-linux ]}:$PATH"
      if [ "$1" = "--font-fidelity" ]; then
        shift
        exec ${pkgs.python3.withPackages (p: [ p.pillow ])}/bin/python3 -I ${../scripts/controlled-tools/font_fidelity.py} \
          --source ${../.} --xvfb ${pkgs.xorg-server}/bin/Xvfb --systemd ${pkgs.systemd}/bin/systemd-run \
          --inspection ${inspectionRuntime} --benchmark ${renderRuntime} "$@"
      fi
      exec ${pkgs.python3}/bin/python3 -I ${../scripts/controlled-tools/refinement_checks.py} \
        --source ${../.} --systemd ${pkgs.systemd}/bin/systemd-run --systemctl ${pkgs.systemd}/bin/systemctl \
        --capture-runtime ${captureObserver} --runtime ${privateRuntime draftRuntime} --xvfb ${pkgs.xorg-server}/bin/Xvfb \
        --old-display ${pkgs.xvfb-run}/bin/xvfb-run --xdotool ${pkgs.xdotool}/bin/xdotool --sentinel ${pkgs.writeText "centaur-unrelated-test-sentinel" "synthetic"} "$@"
    '';
    dbusConfig = "${pkgs.dbus}/share/dbus-1/session.conf";
    dbusForTests = pkgs.dbus;
    waylandTestSeat = import ./gtk4-test-seat.nix { inherit pkgs; };
    runtimeVersions = { gtk = pkgs.gtk4.version; casilda = casilda.version; glib = pkgs.glib.version; };
    updaterPrevious = if updaterFixture || services == null then null else import ./gtk4-embedding-test.nix {
      inherit pkgs services;
      buildId = "0000000";
      sourceTimestamp = 1;
      updaterFixture = true;
    };
  };
  meta = {
    description = "Isolated experimental GTK4 host and separate native GTK4 app via Casilda";
    platforms = [ "aarch64-linux" "x86_64-linux" ];
    mainProgram = if services == null then "centaur-gtk4-test" else "centaur-gtk4";
  };
}
