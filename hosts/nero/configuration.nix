{
  config,
  inputs,
  lib,
  options,
  pkgs,
  ...
}:
let
  antigravityCli = inputs.will-nix.packages.${pkgs.stdenv.hostPlatform.system}.antigravity-cli;
  guixSubstitutesBuilder = config.services.bitcoinCoreGuixSubstitutes.builder;
  guixPublish2KnownHost = lib.removeSuffix "\n" (builtins.readFile ./guix-publish-2-known-host);
  # Ralph talks directly to Forgejo over loopback.
  forgejoLocalUrl = "http://${config.services.forgejoSite.http.address}:${toString config.services.forgejoSite.http.port}";
in
{
  imports = [
    ../../modules/dnsseed.nix
    ./disko.nix
    ./guix-arm-lifecycle.nix
    ./guix-offload.nix
    ./hardware-configuration.nix
    ./arti.nix
    ./dnsseedrs-wireguard.nix
    ./monitoring.nix
    ./ralph-backup.nix
    ./ralph-proxy.nix
    ./ralph-gui-qml.nix
    ./ralph-fork.nix
    ./github-metadata-events.nix
    ./tailscale.nix
  ];

  boot.loader.grub = {
    efiSupport = true;
    efiInstallAsRemovable = true;
  };

  system.stateVersion = "25.11";

  # Protect Forgejo, dnsseedrs, and SSH from OOMs while heavy Ralph jobs enforce MemorySwapMax=0.
  swapDevices = [
    {
      device = "/var/lib/swapfile";
      size = 16 * 1024;
    }
  ];
  boot.kernel.sysctl."vm.swappiness" = 10;

  environment.systemPackages = with pkgs; [
    file
    ripgrep
    neovim
    jq
    sqlite
    lsof
    ncdu
    antigravityCli
  ];

  networking.hostName = "nero";
  networking.useDHCP = true;
  networking.interfaces.enp6s0.ipv6.addresses = [
    {
      address = "2a01:4f9:3100:441f::1";
      prefixLength = 64;
    }
  ];
  networking.defaultGateway6 = {
    address = "fe80::1";
    interface = "enp6s0";
  };

  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 30d";
  };

  services.journald.settings.Journal = {
    SystemMaxUse = "12G";
    MaxRetentionSec = "30day";
  };

  services.bitcoinDnsSeed.mainnet = {
    enable = true;
    threads = 150;
    crawlRate = 30;
  };
  services.bitcoinDnsSeed.signet = {
    enable = true;
    seedNodes = [
      "5.78.116.35:38333"
      "34.254.97.244:38333"
    ];
    threads = 8;
  };
  services.bitcoinDnsSeed.testnet5 = {
    enable = true;
    seedNodes = [
      "148.51.196.40:18353"
      "175.45.182.145:18353"
      "198.206.204.50:18353"
    ];
    threads = 8;
  };

  services.stuntman.enable = true;

  services.openssh.ports = [
    22
    2222
  ];
  services.openssh.extraConfig = ''
    Match LocalPort 22
      DenyUsers root
  '';
  networking.firewall.allowedTCPPorts = [
    22
    2222
  ];

  sops.useSystemdActivation = true;

  sops.secrets.github-metadata-backup-github-token = {
    owner = "gmb-bitcoin";
    group = "github-metadata";
    mode = "0440";
  };

  sops.secrets.github-metadata-backup-forgejo-token = {
    owner = "gmb-bitcoin";
    group = "github-metadata";
    mode = "0440";
  };

  sops.secrets.forgejo-review-bot-webhook-secret = {
    owner = "ralph";
    mode = "0400";
  };

  sops.secrets.ralph-telegram-token = {
    owner = "ralph";
    mode = "0400";
  };

  sops.secrets.ralph-github-api-key = {
    owner = "ralph";
    mode = "0400";
  };

  sops.secrets.ralph-formal-github-token = {
    owner = "ralph";
    mode = "0400";
  };

  sops.secrets.forgejo-review-bot-token = {
    owner = "ralph";
    mode = "0400";
  };

  sops.secrets.niks3-api-token = {
    owner = "niks3";
    group = "niks3";
    mode = "0400";
  };

  sops.secrets.niks3-signing-key = {
    owner = "niks3";
    group = "niks3";
    mode = "0400";
  };

  sops.secrets.niks3-r2-access-key = {
    owner = "niks3";
    group = "niks3";
    mode = "0400";
  };

  sops.secrets.niks3-r2-secret-key = {
    owner = "niks3";
    group = "niks3";
    mode = "0400";
  };

  sops.secrets.guix-publish-2-ssh-key = {
    sopsFile = ../../secrets/nero/guix/nero-to-guix-publish-2;
    format = "binary";
    owner = "root";
    group = "root";
    mode = "0400";
  };

  environment.etc."ssh/guix-publish-2.conf".text = ''
    Host guix-publish-2
      HostName guix2.fish.foo
      User root
      Port 22
      IdentityFile ${config.sops.secrets.guix-publish-2-ssh-key.path}
      IdentitiesOnly yes
  '';

  systemd.tmpfiles.rules = [
    "d /root/.ssh 0700 root root -"
    "L+ /root/.ssh/config - - - - /etc/ssh/guix-publish-2.conf"
  ];

  system.activationScripts.guix-publish-2-known-host.text = ''
    known_host=${lib.escapeShellArg guixPublish2KnownHost}
    install -d -m 0700 /root/.ssh
    touch /root/.ssh/known_hosts
    chmod 600 /root/.ssh/known_hosts
    grep -qxF "$known_host" /root/.ssh/known_hosts || printf '%s\n' "$known_host" >> /root/.ssh/known_hosts
  '';

  services.niks3 = {
    enable = true;
    httpAddr = "127.0.0.1:5751";

    apiTokenFile = config.sops.secrets.niks3-api-token.path;
    signKeyFiles = [ config.sops.secrets.niks3-signing-key.path ];

    s3 = {
      endpoint = "edfc2e5212d83182dfa64fa22e3899ec.r2.cloudflarestorage.com";
      bucket = "nix-cache";
      region = "auto";
      useSSL = true;
      accessKeyFile = config.sops.secrets.niks3-r2-access-key.path;
      secretKeyFile = config.sops.secrets.niks3-r2-secret-key.path;
    };

    readProxy.enable = true;
    cacheUrl = "https://cache.nix.fish.foo";
    serverUrl = "https://cache.nix.fish.foo";

    oidc.providers.github = {
      issuer = "https://token.actions.githubusercontent.com";
      audience = "https://cache.nix.fish.foo";
      boundClaims.repository = [
        "bitcoin/bitcoin"
        "willcl-ark/bitcoin"
        "willcl-ark/bitcoin-core-nightly"
      ];
    };

    gc = {
      enable = true;
      olderThan = "720h";
      failedUploadsOlderThan = "6h";
      schedule = "*-*-* 03:30:00 UTC";
      randomizedDelaySec = 1800;
    };
  };

  services.caddy.virtualHosts."cache.nix.fish.foo".extraConfig = ''
    reverse_proxy 127.0.0.1:5751
  '';

  services.bitcoinCoreGuixSubstitutes = {
    enable = true;
    domain = "guix.fish.foo";
    dataDir = "/gnu/guix-bitcoin";

    signingKey = {
      publicFile = ../../secrets/nero/guix/signing-key.pub;
      privateFile = ../../secrets/nero/guix/signing-key.sec;
      signatureFile = ../../secrets/nero/guix/signing-key.pub.asc;
    };

    builder = {
      enable = true;
      nativeSystems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      publisherHosts = [ "guix-publish-2" ];
    };
  };

  # Keep substitutes cached until space is needed, collecting after publication.
  systemd.services.guix-bitcoin-worker.serviceConfig.ExecStartPost = lib.mkAfter [
    "+${config.services.guix.package}/bin/guix gc --free-space=50GB"
  ];

  # Add guix-arm-offload-private-key to secrets/nero/secrets.yaml before enabling
  # services.neroGuixOffload. Keeping this declaration gated lets the current
  # x86-only deployment continue to build before the AWS host exists.
  sops.secrets.guix-arm-offload-private-key = lib.mkIf config.services.neroGuixOffload.enable {
    owner = guixSubstitutesBuilder.buildUser;
    group = guixSubstitutesBuilder.buildGroup;
    mode = "0400";
  };

  sops.secrets.aws-nero-access-key = {
    owner = guixSubstitutesBuilder.buildUser;
    group = guixSubstitutesBuilder.buildGroup;
    mode = "0400";
  };

  sops.secrets.aws-nero-secret-key = {
    owner = guixSubstitutesBuilder.buildUser;
    group = guixSubstitutesBuilder.buildGroup;
    mode = "0400";
  };

  sops.templates."guix-bitcoin-build-aws-env".content = ''
    AWS_ACCESS_KEY_ID=${config.sops.placeholder."aws-nero-access-key"}
    AWS_SECRET_ACCESS_KEY=${config.sops.placeholder."aws-nero-secret-key"}
    AWS_DEFAULT_REGION=eu-central-1
  '';

  services.neroGuixOffload.hostKey = builtins.readFile ./guix-arm-builder-host-key.pub;
  services.neroGuixOffload.builderArchiveKeyFile = ./guix-arm-builder-archive-key.pub;
  services.neroGuixOffload = {
    enable = true;
    host = "52.59.139.152";
  };

  services.guix.substituters.authorizedKeys =
    options.services.guix.substituters.authorizedKeys.default
    ++ [ ./guix-signing-key.pub ];

  services.forgejoSite = {
    enable = true;
    domain = "git.fish.foo";
    anubis.enable = false;

    admin = {
      user = "willcl-ark";
      email = "will@256k1.dev";
    };

    mailer = {
      enable = true;
      from = "Forgejo <forgejo@fish.foo>";
      protocol = "smtp+starttls";
      smtpAddress = "smtp.mailbox.org";
      smtpPort = 587;
      user = "will@256k1.dev";
    };
  };

  # Only commit-pinned browsing goes through Anubis: scrapers walk it for every
  # commit and path, while agents read PR and issue pages.
  # Anubis serves its challenge assets and pass endpoint under /.within.website.
  # OG passthrough would make Anubis fetch each challenged page from Forgejo.
  services.anubis.instances.forgejo.settings = {
    TARGET = forgejoLocalUrl;
    BIND = config.services.forgejoSite.anubis.bind;
    BIND_NETWORK = "tcp";
    OG_PASSTHROUGH = false;
  };

  services.forgejo.settings.migrations.ALLOWED_DOMAINS =
    lib.mkForce "github.com,*.github.com,git.fish.foo,github-production-user-asset-*.s3.amazonaws.com,cygwin.com,sourceware.org,gitlab.com,*.gitlab.com";
  services.forgejo.settings.migrations.ALLOW_LOCALNETWORKS = lib.mkForce true;
  services.forgejo.settings."git.config" = {
    "\"url.${forgejoLocalUrl}/willcl-ark/github-metadata-backup-bitcoin-bitcoin.git.insteadOf\"" =
      "https://git.fish.foo/willcl-ark/github-metadata-backup-bitcoin-bitcoin.git";
    "\"url.${forgejoLocalUrl}/willcl-ark/github-metadata-backup-bitcoin-core-gui-qml.git.insteadOf\"" =
      "https://git.fish.foo/willcl-ark/github-metadata-backup-bitcoin-core-gui-qml.git";
  };
  services.forgejo.settings.mirror.MIN_INTERVAL = "2m";
  services.forgejo.settings."cron.update_mirrors".SCHEDULE = "@every 1m";
  services.forgejo.settings."cron.update_github_metadata_mirrors".SCHEDULE = "@every 1m";
  services.forgejo.settings.service.DISABLE_REGISTRATION = lib.mkForce false;

  services.forgejo.settings.repository.DISABLE_DOWNLOAD_SOURCE_ARCHIVES = true;

  # Forgejo's archive setting does not cover the API download routes.
  services.caddy.virtualHosts."git.fish.foo".extraConfig = ''
    @sourceArchives path_regexp ^/([^/]+/[^/]+/archive|api/v1/repos/[^/]+/[^/]+/(archive|tarball|zipball|bundle))(/|$)
    respond @sourceArchives 404

    # Scrapers that pass Anubis still run blames and compares against ancient
    # tags, each of which occupies Forgejo for minutes. Ralph reads over loopback.
    @blameCompare path_regexp ^/[^/]+/[^/]+/(blame|compare)(/|$)
    respond @blameCompare 404

    @expensive path_regexp ^(/\.within\.website/|/[^/]+/[^/]+/(src|commits|raw|find|tree-list)/commit(/|$))
    reverse_proxy @expensive ${config.services.forgejoSite.anubis.bind} {
      header_up X-Forwarded-For {client_ip}
      header_up X-Real-IP {client_ip}
      header_up X-Http-Version {http.request.proto}
    }
  '';

  services.forgejo.dump.age = "3d";
  services.forgejo.settings."cron.archive_cleanup" = {
    SCHEDULE = "@every 1h";
    OLDER_THAN = "1h";
  };
  systemd.services.forgejo-dump.serviceConfig.ExecStart =
    lib.mkForce "${lib.getExe config.services.forgejo.package} dump --type ${config.services.forgejo.dump.type} --skip-repo-archives";

  systemd.services.forgejo.preStart = lib.mkAfter ''
    install -D -m 0644 ${./forgejo-custom/footer.tmpl} \
      ${lib.escapeShellArg config.services.forgejo.customDir}/templates/custom/footer.tmpl
    install -D -m 0644 ${./forgejo-custom/ralph-anchor.js} \
      ${lib.escapeShellArg config.services.forgejo.customDir}/public/assets/ralph-anchor.js
  '';

  services.github-metadata-backup.bitcoin = {
    enable = true;
    owner = "bitcoin";
    repository = "bitcoin";
    personalAccessTokenFile = config.sops.secrets.github-metadata-backup-github-token.path;
    timerOnCalendar = "*-*-* *:00/2:00 UTC";

    pushToRemotes = [
      {
        name = "forgejo";
        remote = "${forgejoLocalUrl}/willcl-ark/github-metadata-backup-bitcoin-bitcoin.git";
        user = "willcl-ark";
        tokenFile = config.sops.secrets.github-metadata-backup-forgejo-token.path;
      }
    ];
  };

  services.github-metadata-backup.gui-qml = {
    enable = true;
    owner = "bitcoin-core";
    repository = "gui-qml";
    personalAccessTokenFile = config.sops.secrets.github-metadata-backup-github-token.path;
    timerOnCalendar = "*-*-* *:00/2:00 UTC";

    pushToRemotes = [
      {
        name = "forgejo";
        remote = "${forgejoLocalUrl}/willcl-ark/github-metadata-backup-bitcoin-core-gui-qml.git";
        user = "willcl-ark";
        tokenFile = config.sops.secrets.github-metadata-backup-forgejo-token.path;
      }
    ];
  };

  services.caddy.virtualHosts."bitcoin.fish.foo".extraConfig = ''
    redir /pruned-840k /pruned-840k/
    handle_path /pruned-840k/* {
      root * /data/pruned-840k
      file_server browse
    }
  '';

  services.caddy.virtualHosts."review.fish.foo".extraConfig = ''
    log {
      output file /var/log/caddy/access-review.fish.foo.log
      format filter {
        request>headers delete
      }
    }

    redir / /stats/reviews/
    redir /stats /stats/
    handle_path /stats/* {
      root * ${config.services.ralph.reportDir}/stats
      @reviewPRQuery {
        path_regexp review_index ^/(?:repos/[a-z][a-z0-9_-]*/)?reviews/$
        vars_regexp review_pr {query.pr} ^[1-9][0-9]{0,18}$
      }
      rewrite @reviewPRQuery {re.review_index.0}pr-{re.review_pr.0}.html

      @reviewPRPath path_regexp ^(/(?:repos/[a-z][a-z0-9_-]*/)?reviews/)pr=([1-9][0-9]{0,18})$
      rewrite @reviewPRPath {re.reviewPRPath.1}pr-{re.reviewPRPath.2}.html

      encode zstd gzip
      header {
        Content-Security-Policy "default-src 'none'; style-src 'unsafe-inline'; font-src 'self'; script-src 'self'; connect-src 'self'"
        X-Content-Type-Options nosniff
        Cache-Control "no-cache"
      }
      file_server
    }

    redir /report /report/
    redir /report/ /traces/
    handle_path /report/* {
      root * ${config.services.ralph.reportDir}/reports
      header {
        Content-Security-Policy "default-src 'none'; style-src 'self' 'unsafe-inline'; font-src 'self'; script-src 'self'; connect-src 'self'"
        X-Content-Type-Options nosniff
      }
      file_server
    }

    redir /formal /formal/
    handle_path /formal/* {
      root * ${config.services.ralph.reportDir}/formal
      header {
        Content-Security-Policy "default-src 'none'; style-src 'self' 'unsafe-inline'; font-src 'self'"
        X-Content-Type-Options nosniff
        Cache-Control "no-cache"
      }
      file_server
    }

    handle_path /fonts/* {
      root * ${config.services.ralph.package}/share/ralph-service/fonts
      header {
        X-Content-Type-Options nosniff
        Cache-Control "public, max-age=604800"
      }
      file_server
    }

    handle /feedback/* {
      reverse_proxy 127.0.0.1:8765
    }

    redir /traces /traces/
    handle_path /traces/* {
      root * ${config.services.ralph.reportDir}
      header X-Content-Type-Options nosniff
      @history path_regexp ralph_history ^/(?:(?:[a-z][a-z0-9_-]*/)?[0-9]+/(?:index[.]html)?|index[.]html)?$
      header @history Content-Security-Policy "default-src 'none'; style-src 'unsafe-inline'; font-src 'self'; script-src 'self'; connect-src 'self'"
      @report not path_regexp ^/(?:(?:[a-z][a-z0-9_-]*/)?[0-9]+/(?:index[.]html)?|index[.]html)?$
      header @report Content-Security-Policy "default-src 'none'; style-src 'unsafe-inline'; font-src 'self'; script-src 'self'"
      file_server
    }

    @ralph_webhook {
      method POST
      path /webhooks/forgejo
    }
    handle @ralph_webhook {
      reverse_proxy 127.0.0.1:8765
    }

    @ralph_badge {
      method GET
      path_regexp ^/assets/bitcoin/bitcoin/[1-9][0-9]{0,18}\.png$
    }
    handle @ralph_badge {
      reverse_proxy 127.0.0.1:8765
    }

    handle {
      respond 404
    }
  '';

  services.caddy.virtualHosts."ralph.fish.foo".extraConfig = ''
    redir / https://review.fish.foo/stats/reviews/
    handle {
      respond 404
    }
  '';

  services.ralph = {
    enable = true;
    agyPackage = antigravityCli;
    workers = 3;
    # Preserve Core history and include every repository in the existing backup.
    stateDir = "/var/lib/forgejo-review-bot";
    reportDir = "/var/lib/forgejo-review-reports";
    reportBaseUrl = "https://review.fish.foo/report";
    archiveBaseUrl = "https://review.fish.foo/traces";
    telegram = {
      enable = true;
      botTokenFile = config.sops.secrets.ralph-telegram-token.path;
      chatId = "-1004496254448";
    };
    postMortem = {
      enable = true;
      metadataDir = "/var/lib/github-metadata-backup/bitcoin/pulls";
    };
    formal = {
      enable = true;
      formalMethodsTokenFile = config.sops.secrets.ralph-formal-github-token.path;
      reportBaseUrl = "https://review.fish.foo/formal";
    };
    repositories.core = {
      origin = "${forgejoLocalUrl}/bitcoin/bitcoin.git";
      repository = "bitcoin/bitcoin";
      forgejoApi = "${forgejoLocalUrl}/api/v1/repos/bitcoin/bitcoin";
      repositoryUrl = "https://git.fish.foo/bitcoin/bitcoin";
      webhookSecretFile = config.sops.secrets.forgejo-review-bot-webhook-secret.path;
      forgejoTokenFile = config.sops.secrets.forgejo-review-bot-token.path;
      githubPublication = "off";
      githubTokenFile = config.sops.secrets.ralph-github-api-key.path;
      githubRepository = "bitcoin/bitcoin";
      botLogin = "ralph";
      commentMarker = "<!-- forgejo-review-bot:bitcoin/bitcoin -->";
      workers = 3;
    };
  };

  systemd.services.ralph-telegram = {
    after = [ "sops-install-secrets.service" ];
    wants = [ "sops-install-secrets.service" ];
  };

  systemd.timers.ralph-stats.timerConfig = {
    OnUnitActiveSec = lib.mkForce "5m";
    AccuracySec = "1s";
  };

  systemd.services.ralph = {
    after = [ "sops-install-secrets.service" ];
    wants = [ "sops-install-secrets.service" ];
  };

  systemd.services.ralph-stats = {
    after = [ "sops-install-secrets.service" ];
    wants = [ "sops-install-secrets.service" ];
  };

  systemd.services.ralph-followup = {
    after = [ "sops-install-secrets.service" ];
    wants = [ "sops-install-secrets.service" ];
  };

  systemd.services.ralph-post-mortem = {
    after = [ "sops-install-secrets.service" ];
    wants = [ "sops-install-secrets.service" ];
  };

  systemd.services.ralph-formal = {
    after = [ "sops-install-secrets.service" ];
    wants = [ "sops-install-secrets.service" ];
  };

  systemd.timers.github-metadata-backup-bitcoin.timerConfig.Persistent = true;

  systemd.services.github-metadata-backup-bitcoin = {
    after = [ "sops-install-secrets.service" ];
    wants = [ "sops-install-secrets.service" ];
    script = lib.mkForce ''
      ${config.services.github-metadata-backup.bitcoin.package}/bin/github-metadata-backup \
        --owner=bitcoin \
        --repo=bitcoin \
        --destination=/var/lib/github-metadata-backup/bitcoin/ \
        --personal-access-token-file=${config.sops.secrets.github-metadata-backup-github-token.path}

      ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/bitcoin/ init
      ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/bitcoin/ add state.json issues pulls
      if ! ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/bitcoin/ diff --cached --quiet; then
        ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/bitcoin/ config user.name "bitcoin:bitcoin"
        ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/bitcoin/ config user.email "bitcoin-bitcoin@github-metadata-backup"
        ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/bitcoin/ commit -m "bitcoin:bitcoin GitHub backup from $(date)"
      fi
    '';
  };

  systemd.services.github-metadata-backup-git-pusher-bitcoin = {
    after = [ "sops-install-secrets.service" ];
    wants = [ "sops-install-secrets.service" ];
  };

  systemd.timers.github-metadata-backup-gui-qml.timerConfig.Persistent = true;

  systemd.services.github-metadata-backup-gui-qml = {
    after = [ "sops-install-secrets.service" ];
    wants = [ "sops-install-secrets.service" ];
    script = lib.mkForce ''
      ${config.services.github-metadata-backup.gui-qml.package}/bin/github-metadata-backup \
        --owner=bitcoin-core \
        --repo=gui-qml \
        --destination=/var/lib/github-metadata-backup/gui-qml/ \
        --personal-access-token-file=${config.sops.secrets.github-metadata-backup-github-token.path}

      ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/gui-qml/ init
      ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/gui-qml/ add state.json issues pulls
      if ! ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/gui-qml/ diff --cached --quiet; then
        ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/gui-qml/ config user.name "bitcoin-core:gui-qml"
        ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/gui-qml/ config user.email "bitcoin-core-gui-qml@github-metadata-backup"
        ${pkgs.git}/bin/git -C /var/lib/github-metadata-backup/gui-qml/ commit -m "bitcoin-core:gui-qml GitHub backup from $(date)"
      fi
    '';
  };

  systemd.services.github-metadata-backup-git-pusher-gui-qml = {
    after = [ "sops-install-secrets.service" ];
    wants = [ "sops-install-secrets.service" ];
  };

}
