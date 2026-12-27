{
  description = "Server deployments";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    nero-disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    nero-will-nix = {
      url = "github:willcl-ark/nix/master";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    nero-b10c-nix = {
      url = "github:0xB10C/nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    nero-dnsseedrs = {
      url = "github:willcl-ark/dnsseedrs/main";
      flake = false;
    };
    nero-forgejo-src = {
      url = "github:willcl-ark/forgejo/full-mirror";
      flake = false;
    };
    nero-niks3 = {
      url = "github:Mic92/niks3";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    fish-disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    cdash-disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    cdash-src = {
      url = "github:bitcoin-dev-tools/cdash-server/79dc61be439c1a94707e4f9dc15fb4745d787629";
      flake = false;
    };
    guix-disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    guix-will-nix = {
      url = "github:willcl-ark/nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    inputs:
    let
      hosts = import ./hosts.nix;
      toolPackages = builtins.listToAttrs (
        map
          (system: {
            name = system;
            value = inputs.nixpkgs.legacyPackages.${system};
          })
          [
            "x86_64-linux"
            "aarch64-linux"
          ]
      );
      hostInputs = {
        nero = {
          nixpkgs = inputs.nixpkgs;
          disko = inputs.nero-disko;
          will-nix = inputs.nero-will-nix;
          b10c-nix = inputs.nero-b10c-nix;
          dnsseedrs = inputs.nero-dnsseedrs;
          forgejo-src = inputs.nero-forgejo-src;
          sops-nix = inputs.sops-nix;
          niks3 = inputs.nero-niks3;
        };
        beelink = {
          nixpkgs = inputs.nixpkgs;
          sops-nix = inputs.sops-nix;
          disko = inputs.nero-disko;
        };
        fish = {
          nixpkgs = inputs.nixpkgs;
          disko = inputs.fish-disko;
          sops-nix = inputs.sops-nix;
        };
        cdash = {
          nixpkgs = inputs.nixpkgs;
          disko = inputs.cdash-disko;
          cdash-src = inputs.cdash-src;
          sops-nix = inputs.sops-nix;
        };
        guix = {
          nixpkgs = inputs.nixpkgs;
          disko = inputs.guix-disko;
          will-nix = inputs.guix-will-nix;
          sops-nix = inputs.sops-nix;
        };
      };
    in
    {
      nixosConfigurations = builtins.mapAttrs (
        name: host:
        hostInputs.${host.inputGroup}.nixpkgs.lib.nixosSystem {
          system = host.system;
          specialArgs.inputs = hostInputs.${host.inputGroup};
          modules = [
            ./modules/common.nix
            (./hosts + "/${name}")
          ];
        }
      ) hosts;
      formatter = builtins.mapAttrs (_: pkgs: pkgs.nixfmt-tree) toolPackages;
      packages = builtins.mapAttrs (_: pkgs: {
        inherit (pkgs) nixos-anywhere;
      }) toolPackages;
      devShells = builtins.mapAttrs (_: pkgs: {
        default = pkgs.mkShell {
          packages = with pkgs; [
            git
            jq
            just
            rsync
            util-linux # flock serializes Nero deployments from this workstation.
            nixos-rebuild
            nixos-anywhere
            openssh
            age
            sops
            ssh-to-age
          ];
        };
      }) toolPackages;
    };
}
