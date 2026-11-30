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
      additionalPaths = [ centaur previous ];
      sharedDirectories.pilot = {
        source = exportDir;
        target = "/mnt/runtime-pilot";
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
    run = "runuser -u pilot -- "
    probe = "python3 -B ${scripts}/experiments/host-runtime-pilot/"
    machine.succeed(run + probe + "exercise.py /mnt/runtime-pilot/cache /mnt/runtime-pilot/receipt.json ${receiptHash} ${previous} /tmp/transfer.json", timeout=1800)
    emulated = not os.access("/dev/kvm", os.R_OK | os.W_OK)
    machine.succeed(run + probe + "protocol.py ${receipt.root}/bin/omp ${centaur}/share/centaur-gtk4-test /tmp/protocol.json" + (" --emulated" if emulated else ""), timeout=900)
    machine.succeed(run + "dbus-run-session -- xvfb-run -a " + probe + "peers.py --bin ${centaur}/bin --checker ${centaur}/bin/centaur-gtk4-preview --omp ${receipt.root}/bin/omp --out /tmp/peers.json", timeout=1000)
    result = {test: json.loads(machine.succeed("cat /tmp/" + test + ".json")) for test in ["transfer","protocol","peers"]}
    result.update(kernel=machine.succeed("uname -srmo").strip(), emulated=emulated)
    Path(os.environ["CENTAUR_PILOT_RESULT"]).write_text(json.dumps(result, indent=2) + "\n")
  '';
}
