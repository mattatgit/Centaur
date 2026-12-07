# All external packages are realised and signature-checked before this test evaluates.
{ centaur, system, ompRoot, baselineRoot }:
let
  pkgs = centaur.inputs.nixpkgs.legacyPackages.${system};
  candidate = centaur.packages.${system}.gtk4-preview;
  checker = candidate.draftChecker;
  omp = builtins.storePath ompRoot;
  baseline = builtins.storePath baselineRoot;
  run = pkgs.writeShellScript "centaur-agent-gates" ''
    set -eu
    cd /tmp
    python3 ${centaur}/scripts/controlled-tools/check.py --bin-dir ${candidate}/bin \
      --omp ${omp}/bin/omp --checker ${checker}/bin/centaur-check-draft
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
    environment.systemPackages = [ pkgs.git pkgs.python3 pkgs.xvfb-run pkgs.xauth pkgs.xorg-server ];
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
    if machine.execute("test -f /tmp/comparison.jsonl")[0] == 0:
        machine.copy_from_vm("/tmp/comparison.jsonl")
    assert status == 0, "The native tool gate or comparison failed"
  '';
}).driver
