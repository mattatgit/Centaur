{ pkgs, receipt, receiptHash, centaur, previous, scripts, exportDir }:
pkgs.testers.runNixOSTest {
  name = "centaur-host-cache-pilot";
  nodes.machine = { lib, ... }: {
    virtualisation = {
      cores = 2;
      memorySize = 4096;
      diskSize = 6000;
      writableStore = true;
      writableStoreUseTmpfs = false;
      # Rehash the previous release from a real guest filesystem. Its large
      # source tree can exhaust the runner's virtiofs handles during rollback.
      useNixStoreImage = true;
      additionalPaths = [ centaur previous scripts ];
      sharedDirectories.pilot = {
        source = exportDir;
        target = "/mnt/runtime-pilot";
        writable = false;
      };
      sharedDirectories.previousSignatures = {
        source = exportDir + "-prior";
        target = "/mnt/previous-signatures";
        writable = false;
      };
    };
    users.users.pilot.isNormalUser = true;
    nix.enable = true;
    nix.settings = {
      experimental-features = [ "nix-command" ];
      trusted-public-keys = lib.mkAfter [ receipt.publicKey ];
      max-jobs = lib.mkForce 0;
      builders = lib.mkForce "";
      substituters = lib.mkForce [];
      fallback = false;
    };
    environment.systemPackages = [ pkgs.python3 pkgs.git pkgs.util-linux pkgs.procps pkgs.xvfb-run pkgs.dbus ];
  };
  testScript = ''
    import json
    import os
    from pathlib import Path

    machine.start()
    machine.wait_for_unit("multi-user.target")
    machine.succeed("grep -qx 'ID=nixos' /etc/os-release")
    machine.succeed("install -d -m 700 /tmp/previous-cache && cp /mnt/previous-signatures/* /tmp/previous-cache/")
    machine.succeed("nix store copy-sigs --recursive --substituter file:///tmp/previous-cache ${previous}")
    machine.succeed("nix store verify --no-contents --recursive --sigs-needed 1 ${previous}")
    run = "runuser -u pilot -- "
    probe = "python3 -B ${scripts}/experiments/host-runtime-pilot/"
    emulated = not os.access("/dev/kvm", os.R_OK | os.W_OK)
    output = Path(os.environ["CENTAUR_PILOT_RESULT"])
    result = dict(kernel=machine.succeed("uname -srmo").strip(), emulated=emulated, completed=False)
    def check(stage, command, timeout):
        result["stage"] = stage
        output.write_text(json.dumps(result, indent=2) + "\n")
        machine.succeed(command, timeout=timeout)
        result[stage] = json.loads(machine.succeed("cat /tmp/" + stage + ".json"))
        output.write_text(json.dumps(result, indent=2) + "\n")
    check("transfer", run + probe + "exercise.py /mnt/runtime-pilot/cache /mnt/runtime-pilot/receipt.json ${receiptHash} ${previous} /tmp/transfer.json", 1800)
    check("protocol", run + probe + "protocol.py ${receipt.root}/bin/omp ${centaur}/share/centaur-gtk4-test /tmp/protocol.json" + (" --emulated" if emulated else ""), 900)
    check("peers", run + "dbus-run-session -- xvfb-run -a " + probe + "peers.py --bin ${centaur}/bin --checker ${centaur}/bin/centaur-gtk4-preview --omp ${receipt.root}/bin/omp --out /tmp/peers.json", 1000)
    result.update(stage="complete", completed=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
  '';
}
