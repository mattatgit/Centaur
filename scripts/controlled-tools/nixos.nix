# All external packages are realised and signature-checked before this test evaluates.
{ centaur, system, ompRoot, baselineRoot, fullHostRoot }:
let
  pkgs = centaur.inputs.nixpkgs.legacyPackages.${system};
  candidate = centaur.packages.${system}.gtk4-preview;
  checker = candidate.draftChecker;
  omp = builtins.storePath ompRoot;
  baseline = builtins.storePath baselineRoot;
  fullHost = builtins.storePath fullHostRoot;
  run = pkgs.writeShellScript "centaur-agent-gates" ''
    set -eu
    cd /tmp
    python3 ${centaur}/scripts/controlled-tools/check.py --bin-dir ${candidate}/bin \
      --omp ${omp}/bin/omp --checker ${checker}/bin/centaur-check-draft
    python3 ${centaur}/scripts/controlled-tools/compare.py --verify-live-validator --baseline ${baseline}/bin \
      --candidate ${candidate}/bin --omp ${omp}/bin/omp --checker ${checker}/bin/centaur-check-draft \
      --out /tmp/validator-preflight.jsonl
    mkdir /tmp/refinement
    bash ${centaur}/scripts/controlled-tools/refinement_suite.sh ${candidate.refinementPython}/bin/python3 ${centaur}/scripts/controlled-tools \
      ${candidate}/bin ${omp}/bin/omp ${checker}/bin/centaur-check-draft ${baseline}/bin \
      ${candidate.refinementCheck}/bin/centaur-refinement-check ${candidate.precisionProbe}/bin/centaur-fixture-render /tmp/refinement ${candidate.inspectionView}/bin/centaur-inspection-view ${fullHost}/bin
    xvfb-run -a python3 ${centaur}/scripts/controlled-tools/compare.py --baseline ${baseline}/bin \
      --candidate ${candidate}/bin --omp ${omp}/bin/omp --checker ${checker}/bin/centaur-check-draft \
      --out /tmp/comparison.jsonl
  '';
in (pkgs.testers.runNixOSTest {
  name = "centaur-controlled-tools";
  nodes.machine = {
    virtualisation.memorySize = 3072;
    virtualisation.cores = 2;
    virtualisation.additionalPaths = [ run ];
    users.users.bench = { isNormalUser = true; uid = 1000; };
    environment.systemPackages = [ pkgs.git pkgs.python3 pkgs.xvfb-run pkgs.xauth pkgs.xorg-server pkgs.util-linux pkgs.iproute2 ];
  };
  testScript = ''
    machine.start()
    machine.wait_for_unit("multi-user.target")
    machine.succeed("systemctl start user@1000.service")
    machine.wait_until_succeeds("test -S /run/user/1000/bus")
    status, output = machine.execute(
        "unshare --net -- sh -ec 'ip link set lo up; exec runuser -u bench -- ${run}'",
        timeout=1500,
    )
    print(output)
    if status != 0:
        print(machine.execute(
            "runuser -u bench -- env XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus "
            "systemd-run --user --scope --collect -p MemoryMax=768M -p TasksMax=96 -p CPUQuota=100% -p RuntimeMaxSec=30s "
            "xvfb-run -a ${candidate.standalone}/bin/standalone-launch validate org.centaur.App00000000000000000000000000000000 "
            "${centaur}/tests/fixtures/prompts/editor.json"
        ))
    if machine.execute("test -f /tmp/comparison.jsonl")[0] == 0:
        machine.copy_from_machine("/tmp/comparison.jsonl")
    if machine.execute("test -d /tmp/refinement")[0] == 0:
        machine.copy_from_machine("/tmp/refinement")
    assert status == 0, "The native tool gate or comparison failed"
  '';
}).driver
