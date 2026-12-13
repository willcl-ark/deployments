{
  config,
  inputs,
  pkgs,
  ...
}:
let
  forgejoUrl = "http://${config.services.forgejoSite.http.address}:${toString config.services.forgejoSite.http.port}";
in
{
  sops.secrets.ralph-gui-qml-webhook-secret = {
    owner = config.services.ralph.user;
    mode = "0400";
  };

  services.ralph.repositories.gui = {
    workers = 1;
    strategy = "gui";
    origin = "${forgejoUrl}/bitcoin-core/gui-qml.git";
    repository = "bitcoin-core/gui-qml";
    forgejoApi = "${forgejoUrl}/api/v1/repos/bitcoin-core/gui-qml";
    repositoryUrl = "https://git.fish.foo/bitcoin-core/gui-qml";
    webhookSecretFile = config.sops.secrets.ralph-gui-qml-webhook-secret.path;
    forgejoTokenFile = config.sops.secrets.forgejo-review-bot-token.path;
    githubRepository = "bitcoin-core/gui-qml";
    githubTokenFile = config.sops.secrets.ralph-github-api-key.path;
    githubPublication = "full";
    botLogin = "ralph";
    submodules.bitcoin = "https://github.com/bitcoin/bitcoin";
    writeVerifierEnvironment =
      inputs.will-nix.packages.${pkgs.stdenv.hostPlatform.system}.ralph-gui-verifier-env;
  };
}
