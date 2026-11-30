{ pkgs, bundle }:
let
  candidates = import ./packages.nix { inherit pkgs bundle; };
in pkgs.testers.runNixOSTest {
  name = "centaur-runtime-study";
  nodes.machine = { ... }: {
    virtualisation.memorySize = 3072;
    virtualisation.cores = 2;
    users.users.study.isNormalUser = true;
    environment.systemPackages = [ pkgs.python3 pkgs.procps pkgs.util-linux ];
  };
  testScript = ''
    import json
    import os
    from pathlib import Path

    machine.start()
    machine.wait_for_unit("multi-user.target")
    machine.succeed("grep -qx 'ID=nixos' /etc/os-release")
    emulator_flag = " --emulated" if not os.access("/dev/kvm", os.R_OK | os.W_OK) else ""
    print(machine.succeed(
        "runuser -u study -- python3 ${./probe.py} "
        "${candidates.omp}/bin/omp ${candidates.pi}/bin/pi ${candidates.adapter}/bin/adapter "
        "/tmp/runtime-protocol.json" + emulator_flag,
        timeout=1200,
    ))
    results = json.loads(machine.succeed("cat /tmp/runtime-protocol.json"))
    output = Path(os.environ["CENTAUR_VM_RESULT"])
    output.write_text(json.dumps(dict(kernel=machine.succeed("uname -srmo").strip(), clients=results), indent=2))
    for runtime, result in results.items():
        assert all(t["correct"] for t in result["trials"]), runtime
        assert all(any(h["image"] and h["credential"] for h in t["http"]) for t in result["trials"]), runtime
        assert all(not h["tools"] for t in result["trials"] for h in t["http"]), runtime
        assert result["cancellation"]["cancelMs"] is not None, runtime
  '';
}
