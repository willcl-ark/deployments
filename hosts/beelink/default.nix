{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:
let
  benchQueue = pkgs.writeShellScriptBin "bench-queue" ''
    exec ${pkgs.python3}/bin/python3 ${./queue.py} "$@"
  '';
  # Each experiment has its own profiles, results and page under its name.
  # The baseline's page is the site root.
  experiments = builtins.attrNames (builtins.readDir ./experiments);
  otherExperiments = lib.remove "baseline" experiments;
  benchmarkPython = pkgs.python3.withPackages (ps: [
    ps.matplotlib
    ps.numpy
  ]);
in
{
  imports = [
    ./hardware-configuration.nix
    ./disko.nix
    inputs.disko.nixosModules.disko
    inputs.sops-nix.nixosModules.sops
  ];

  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;
  hardware.enableRedistributableFirmware = true;
  powerManagement.cpuFreqGovernor = "performance";

  networking.hostName = "beelink";
  networking.networkmanager.enable = true;
  users.users.will = {
    isNormalUser = true;
    linger = true;
    extraGroups = [
      "wheel"
      "networkmanager"
    ];
    openssh.authorizedKeys.keyFiles = [ ../../public-keys/will.pub ];
  };
  security.sudo.wheelNeedsPassword = false;

  nixpkgs.config.allowUnfreePredicate =
    pkg:
    builtins.elem (lib.getName pkg) [
      "antigravity-cli"
      "claude-code"
    ];

  environment.systemPackages = with pkgs; [
    antigravity-cli
    claude-code
    codex
    bubblewrap
    perf
    bpftrace
    flamegraph
    gdb
    valgrind
    strace
    sysstat
    iotop
    fio
    nvme-cli
    smartmontools
    lm_sensors
    numactl
    rsync
    tmux
    benchmarkPython
    benchQueue
    vim
  ];

  # The runner reads io.stat and applies memory limits in a user scope.
  systemd.services."user@".serviceConfig.Delegate = "cpu cpuset io memory pids";

  systemd.tmpfiles.rules = [
    "L+ /usr/bin/bwrap - - - - ${pkgs.bubblewrap}/bin/bwrap"
    "d /srv/bench 0755 will users -"
    "d /srv/bench-public 0755 will users -"
  ]
  ++ map (name: "L+ /srv/bench/${name} - - - - ${./workspace}/${name}") (
    builtins.attrNames (builtins.readDir ./workspace)
  )
  ++ lib.concatMap (
    name:
    [ "d /srv/bench/${name} 0755 will users -" ]
    ++ map (file: "L+ /srv/bench/${name}/${file} - - - - ${./experiments}/${name}/${file}") (
      builtins.attrNames (builtins.readDir (./experiments + "/${name}"))
    )
  ) experiments;

  systemd.user.services.bench-queue = {
    description = "Run queued Bitcoin Core benchmarks";
    wantedBy = [ "default.target" ];
    unitConfig.ConditionUser = "will";
    serviceConfig = {
      WorkingDirectory = "/srv/bench";
      ExecStart = "${benchQueue}/bin/bench-queue work";
      Environment = "PATH=/run/wrappers/bin:/run/current-system/sw/bin";
      Restart = "on-failure";
      RestartSec = 5;
    };
  };

  systemd.services.benchmark-page = {
    description = "Render the benchmark dashboard";
    wantedBy = [ "multi-user.target" ];
    after = [ "systemd-tmpfiles-setup.service" ];
    before = [ "nginx.service" ];
    serviceConfig = {
      Type = "oneshot";
      User = "will";
      ExecStart = map (
        name: "${benchmarkPython}/bin/python3 ${./workspace}/publish.py /srv/bench/${name}"
      ) experiments;
      RemainAfterExit = true;
    };
  };

  systemd.services.benchmark-status = {
    description = "Read live Bitcoin Core benchmark progress";
    wantedBy = [ "multi-user.target" ];
    serviceConfig = {
      User = "will";
      ExecStart = "${pkgs.python3}/bin/python3 ${./workspace}/status.py";
      Restart = "on-failure";
      NoNewPrivileges = true;
      ProtectSystem = "strict";
      ProtectHome = true;
    };
  };

  services.nginx = {
    enable = true;
    virtualHosts."benchmark" = {
      listen = [
        {
          addr = "127.0.0.1";
          port = 8080;
        }
      ];
      root = "/srv/bench-public";
      extraConfig = ''
        disable_symlinks on;
        add_header Cache-Control "no-cache";
      '';
      locations."= /api/status.json".proxyPass = "http://127.0.0.1:8081";
      locations."= /results.tsv".alias = "/srv/bench/baseline/results.tsv";
      locations."= /commentary.md".alias = "/srv/bench/baseline/commentary.md";
      locations."~ ^/(${lib.concatStringsSep "|" otherExperiments})/(results\\.tsv|commentary\\.md)$".alias = "/srv/bench/$1/$2";
    };
  };

  sops = {
    defaultSopsFile = ../../secrets/beelink/secrets.yaml;
    age.sshKeyPaths = [ "/etc/ssh/ssh_host_ed25519_key" ];
    secrets."cloudflared/tunnel-token" = { };
  };

  systemd.services.benchmark-tunnel = {
    description = "Publish the Beelink benchmark dashboard";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" ];
    after = [
      "network-online.target"
      "nginx.service"
    ];
    serviceConfig = {
      DynamicUser = true;
      LoadCredential = "token:${config.sops.secrets."cloudflared/tunnel-token".path}";
      ExecStart = "${pkgs.cloudflared}/bin/cloudflared tunnel --no-autoupdate --metrics 127.0.0.1:20241 run --token-file %d/token";
      Restart = "always";
      RestartSec = 5;
    };
  };

  # The AQC113 has twice lost its link under benchmark load and kept it down
  # until a reboot. Rebinding its driver reinitialises the card.
  systemd.services.ethernet-watchdog = {
    description = "Reset the Ethernet card when its link stays down";
    startAt = "minutely";
    serviceConfig = {
      Type = "oneshot";
      RuntimeDirectory = "ethernet-watchdog";
      RuntimeDirectoryPreserve = true;
    };
    script = ''
      card=0000:c3:00.0
      down=/run/ethernet-watchdog/down
      if [[ $(cat /sys/class/net/eno1/carrier 2>/dev/null) == 1 ]]; then
        rm -f "$down"
        millidegrees=$(cat /sys/bus/pci/devices/$card/hwmon/hwmon*/temp1_input)
        echo "eno1 link up, card at $((millidegrees / 1000)) C"
      elif [[ ! -e $down ]]; then
        touch "$down"
        echo "eno1 has no link"
      else
        echo "eno1 has had no link for two checks, rebinding $card"
        rm -f "$down"
        echo "$card" > /sys/bus/pci/drivers/atlantic/unbind || true
        sleep 2
        echo "$card" > /sys/bus/pci/drivers/atlantic/bind
      fi
    '';
  };

  system.stateVersion = "26.11";
}
