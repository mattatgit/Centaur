{
  description = "Centaur — a native, collaborative app workshop";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";
  inputs.landline.url = "github:mattatgit/landline/205fc1185335dc1c85b359af7673f6e5d7653222";
  # Coherent GTK 4.24 / GLib 2.90 stack for this experiment only.
  inputs.gtk-nixpkgs.url = "github:NixOS/nixpkgs/b0cafddb6da84ccdbe4debc8f2779c287bcff9a8";
  outputs = { self, nixpkgs, landline, gtk-nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" "aarch64-darwin" ];
      eachSystem = nixpkgs.lib.genAttrs systems;
      # Keep GNOME's native Qt title bar, buttons, shadows and resize handling.
      # Patch only the frame path so its bottom uses the same 12 px radius.
      wayland = pkgs: pkgs.qt6.qtwayland.overrideAttrs (old: {
        # Keep this dependency keyed by patch contents, not the whole Centaur
        # source snapshot, so unrelated app edits can reuse the Qt build.
        patches = (old.patches or [ ]) ++ [
          (builtins.toFile "centaur-adwaita-bottom-corners.patch"
            (builtins.readFile ./packaging/patches/qt-adwaita-bottom-corners.patch))
        ];
        buildInputs = (old.buildInputs or [ ]) ++ [ pkgs.qt6.qtsvg ];
        cmakeFlags = (old.cmakeFlags or [ ]) ++ [ "-DFEATURE_wayland_decoration_adwaita=ON" ];
        postInstall = (old.postInstall or "") + ''
          test -f "$out/lib/qt-6/plugins/wayland-decoration-client/libadwaita.so"
        '';
      });
      qtPackages = pkgs: with pkgs.qt6; [ qtbase qtdeclarative qtsvg ]
        ++ pkgs.lib.optional pkgs.stdenv.hostPlatform.isLinux (wayland pkgs);
      qmlPath = pkgs: pkgs.lib.makeSearchPath "lib/qt-6/qml" (qtPackages pkgs);
      pluginPath = pkgs: pkgs.lib.makeSearchPath "lib/qt-6/plugins" (qtPackages pkgs);
      network = pkgs: pkgs.rustPlatform.buildRustPackage {
        pname = "centaur-network";
        version = "0.3.0";
        src = ./networking;
        cargoLock.lockFile = builtins.toFile "Cargo.lock" (builtins.readFile ./networking/Cargo.lock);
        doCheck = true;
      };
      package = pkgs: serviceOnly:
        let
          libs = if serviceOnly then (with pkgs.qt6; [ qtbase qtdeclarative qtsvg ]) else qtPackages pkgs;
          imports = pkgs.lib.makeSearchPath "lib/qt-6/qml" libs;
          plugins = pkgs.lib.makeSearchPath "lib/qt-6/plugins" libs;
        in pkgs.stdenv.mkDerivation {
        pname = if serviceOnly then "centaur-services" else "centaur";
        version = "0.3.1";
        src = if serviceOnly then pkgs.lib.cleanSourceWith {
          src = self;
          filter = path: type:
            let relative = pkgs.lib.removePrefix (toString self + "/") path;
            in path == toString self || relative == "CMakeLists.txt"
              || builtins.any (directory: relative == directory || pkgs.lib.hasPrefix (directory + "/") relative)
                [ "src" "templates" "assets" "tests" "prompts" ];
        } else self;
        nativeBuildInputs = with pkgs; [ cmake ninja qt6.wrapQtAppsHook ];
        buildInputs = libs;
        cmakeFlags = [ "-DBUILD_TESTING=ON"
          "-DCENTAUR_NETWORK_EXECUTABLE=${network pkgs}/bin/centaur-network"
          "-DCENTAUR_BUILD_ID=${if serviceOnly then "service" else self.shortRev or self.dirtyShortRev or "dev"}" ]
          ++ pkgs.lib.optional serviceOnly "-DCENTAUR_SERVICE_ONLY=ON";
        nativeCheckInputs = [ pkgs.git pkgs.openssl pkgs.python3 ] ++ pkgs.lib.optional pkgs.stdenv.hostPlatform.isLinux pkgs.gdb;
        doCheck = true;
        preCheck = ''
          export QT_QPA_PLATFORM=offscreen
          export QT_QUICK_BACKEND=software
          export QT_FORCE_STDERR_LOGGING=1
          export QML_IMPORT_PATH="${imports}"
          export QT_PLUGIN_PATH="${plugins}"
          export XDG_CACHE_HOME="$TMPDIR/centaur-cache"
          mkdir -p "$XDG_CACHE_HOME"
          export XDG_RUNTIME_DIR="$TMPDIR/centaur-runtime"
          mkdir -p "$XDG_RUNTIME_DIR"
          chmod 700 "$XDG_RUNTIME_DIR"
          ${pkgs.lib.optionalString pkgs.stdenv.hostPlatform.isLinux ''
            export LC_ALL=C.UTF-8
            export FONTCONFIG_FILE="${pkgs.makeFontsConf { fontDirectories = [ pkgs.dejavu_fonts ]; }}"
          ''}
        '';
        checkPhase = ''
          runHook preCheck
          if ctest --output-on-failure; then
            runHook postCheck
          else
            ${pkgs.lib.optionalString (pkgs.stdenv.hostPlatform.isLinux && !serviceOnly) ''
              gdb --batch -ex 'set pagination off' -ex 'set debuginfod enabled off' \
                -ex run -ex 'thread apply all bt' --args ./centaur --embedding-smoke-test || true
            ''}
            exit 1
          fi
        '';
        # Application projects are real local Git repositories.
        qtWrapperArgs = [ "--prefix" "PATH" ":" (pkgs.lib.makeBinPath [ pkgs.git pkgs.openssl ])
          "--prefix" "QML_IMPORT_PATH" ":" imports ];
        meta = {
          description = "Native canvas and shared conversation for building native apps";
          mainProgram = "centaur";
          platforms = systems;
        };
      };
    in {
      nixosModules.figma-reader = import ./packaging/figma-reader.nix;
      packages = eachSystem (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          nativeMesa = landline.inputs.nixpkgs.legacyPackages.${system}.mesa;
          centaur = package pkgs false;
          services = package pkgs true;
          testLauncher = pkgs.writeShellApplication {
            name = "centaur-landline-test";
            text = ''
              export CENTAUR_TEST_CENTAUR=${centaur}/bin/centaur
              export CENTAUR_TEST_LANDLINE=${landline.packages.${system}.default}/bin/landline
              export CENTAUR_TEST_MESA_VENDOR=${pkgs.mesa}/share/glvnd/egl_vendor.d/50_mesa.json
              export CENTAUR_TEST_MESA_DRIVERS=${pkgs.mesa}/lib/dri
              export CENTAUR_TEST_NATIVE_EGL_VENDOR=${nativeMesa}/share/glvnd/egl_vendor.d/50_mesa.json
              export CENTAUR_TEST_NATIVE_DRI=${nativeMesa}/lib/dri
              ${builtins.readFile ./scripts/landline-embedding-test.sh}
            '';
          };
        in { default = centaur; } // pkgs.lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
          controlled-tools-live = let
            candidate = self.packages.${system}.gtk4-preview;
          in pkgs.writeShellScriptBin "controlled-tools-live" ''
            export PATH="${pkgs.git}/bin:$PATH"
            exec ${candidate.python}/bin/python3 -I ${self}/scripts/controlled-tools/live.py \
              --candidate "${candidate}" --checker "${candidate.draftChecker}/bin/centaur-check-draft" "$@"
          '';
          controlled-tools-refinement = let
            candidate = self.packages.${system}.gtk4-preview;
          in pkgs.writeShellScriptBin "controlled-tools-refinement" ''
            export PATH="${pkgs.git}/bin:$PATH"
            exec ${candidate.refinementPython}/bin/python3 -I ${self}/scripts/controlled-tools/live.py \
              --candidate "${candidate}" --checker "${candidate.draftChecker}/bin/centaur-check-draft" \
              --refinement-probe "${candidate.precisionProbe}/bin/centaur-fixture-render" "$@"
          '';
          live-draft-audit = pkgs.writeShellScriptBin "live-draft-audit" ''
            exec ${pkgs.python3}/bin/python3 -I ${./scripts/acceptance/inspect_framework_runtime.py}
          '';
          live-draft-canvas = let
            candidate = self.packages.${system}.gtk4-preview;
          in pkgs.writeShellScriptBin "live-draft-canvas" ''
            profile="''${XDG_STATE_HOME:-$HOME/.local/state}/centaur-acceptance/live-draft-canvas-${self.shortRev or self.dirtyShortRev or "dev"}"
            case "''${1:-}" in
              --last-creation) exec "${pkgs.python3}/bin/python3" -I "${self}/scripts/controlled-tools/creation_timing.py" "$profile/diagnostics/creations" ;;
              --preflight) set -- --runtime-preflight ;;
              "") set -- ;;
              *) echo "Use --preflight, --last-creation, or no argument." >&2; exit 2 ;;
            esac
            export CENTAUR_LIVE_DRAFT_CANVAS=1 CENTAUR_REQUIRE_RUNTIME_MATCH=1
            export CENTAUR_EXPECTED_FRONTEND="${candidate}"
            export CENTAUR_AGENT_DRAFT_CHECKER="${candidate.draftChecker}/bin/centaur-check-draft"
            exec "${candidate}/bin/centaur-gtk4" --data-dir "$profile" "$@"
          '';
          private-inspection-pair = let
            candidate = self.packages.${system}.gtk4-preview;
          in pkgs.writeShellScriptBin "private-inspection-pair" ''
            export PATH="${pkgs.git}/bin:$PATH"
            exec ${candidate.refinementPython}/bin/python3 -I ${self}/scripts/controlled-tools/inspection_live.py \
              --candidate "${candidate}" --checker "${candidate.draftChecker}/bin/centaur-check-draft" \
              --probe "${candidate.precisionProbe}/bin/centaur-fixture-render" \
              --systemd-run "${pkgs.systemd}/bin/systemd-run" \
              --view "${candidate.inspectionView}/bin/centaur-inspection-view" "$@"
          '';
          composer-peer-check = pkgs.writeShellScriptBin "composer-peer-check" ''
            exec ${self.packages.${system}.gtk4-preview}/bin/centaur-gtk4-integration-check --composer-peer "$@"
          '';
          deploy-acceptance = let
            candidate = self.packages.${system}.gtk4-preview;
          in pkgs.writeShellScriptBin "deploy-acceptance" ''
            export PATH="${pkgs.git}/bin:$PATH"
            export CENTAUR_ACCEPTANCE_PACKAGE="${candidate}"
            export CENTAUR_ACCEPTANCE_RUNTIME="${candidate.standalone}"
            exec ${candidate.python}/bin/python3 -I ${./scripts/deploy-acceptance.py} "$@"
          '';
          landline-test-client = landline.packages.${system}.default;
          landline-embedding-test = pkgs.symlinkJoin {
            name = "centaur-landline-embedding-test";
            paths = [ centaur testLauncher ];
            postBuild = ''
              test -f ${pkgs.mesa}/share/glvnd/egl_vendor.d/50_mesa.json
              test -f ${nativeMesa}/share/glvnd/egl_vendor.d/50_mesa.json
              mkdir -p "$out/share/centaur-landline-test"
              cp ${landline}/LICENSE "$out/share/centaur-landline-test/Landline-LICENSE"
              echo 205fc1185335dc1c85b359af7673f6e5d7653222 > "$out/share/centaur-landline-test/source-revision"
            '';
            meta.mainProgram = "centaur-landline-test";
          };
        } // pkgs.lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
          standalone-gtk-runtime = import ./packaging/standalone-runtime.nix { pkgs = gtk-nixpkgs.legacyPackages.${system}; };
          gtk4-preview = import ./packaging/gtk4-embedding-test.nix {
            pkgs = gtk-nixpkgs.legacyPackages.${system};
            buildId = self.shortRev or self.dirtyShortRev or "dev";
            sourceTimestamp = self.lastModified or 0;
            inherit services;
          };
        } // pkgs.lib.optionalAttrs (system == "aarch64-linux") {
          gtk4-embedding-test = import ./packaging/gtk4-embedding-test.nix {
            pkgs = gtk-nixpkgs.legacyPackages.${system};
            buildId = self.shortRev or self.dirtyShortRev or "dev";
          };
        });
      devShells = eachSystem (system:
        let pkgs = nixpkgs.legacyPackages.${system}; in {
          default = pkgs.mkShell {
            inputsFrom = [ self.packages.${system}.default ];
            packages = [ pkgs.git pkgs.openssl pkgs.cargo pkgs.rustc pkgs.rustfmt pkgs.clippy ];
            shellHook = ''
              export QML_IMPORT_PATH="${qmlPath pkgs}"
              export QT_PLUGIN_PATH="${pluginPath pkgs}"
            '';
          };
        });
      checks = eachSystem (system: { prototype = self.packages.${system}.default; });
    };
}
