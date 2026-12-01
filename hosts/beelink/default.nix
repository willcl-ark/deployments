{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:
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
    python3
    vim
  ];

  # The runner reads io.stat and applies memory limits in a user scope.
  systemd.services."user@".serviceConfig.Delegate = "cpu cpuset io memory pids";

  systemd.tmpfiles.rules = [
    "L+ /usr/bin/bwrap - - - - ${pkgs.bubblewrap}/bin/bwrap"
    "d /srv/bench 0755 will users -"
    "d /srv/bench-public 0755 will users -"
    "f /srv/bench-public/index.html 0644 will users - <title>Beelink benchmarks</title><h1>Beelink benchmarks</h1><p>No completed runs yet.</p>"
  ]
  ++ map (name: "L+ /srv/bench/${name} - - - - ${./workspace}/${name}") (
    builtins.attrNames (builtins.readDir ./workspace)
  );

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
      locations."/".extraConfig = "disable_symlinks on;";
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

  system.stateVersion = "26.11";
}
