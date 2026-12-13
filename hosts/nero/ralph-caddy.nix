{ config, lib, ... }:
let
  ralph = config.services.ralph;
  ralphUpstream = "${ralph.listenAddress}:${toString ralph.port}";
  csp = {
    static = "default-src 'none'; style-src 'self' 'unsafe-inline'; font-src 'self'; script-src 'self'";
    interactive = "default-src 'none'; style-src 'self' 'unsafe-inline'; font-src 'self'; script-src 'self'; connect-src 'self'";
  };
  historyPattern = "^/(?:(?:[a-z][a-z0-9_-]*/)?[0-9]+/(?:index[.]html)?|index[.]html)?$";
in
{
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
      root * ${ralph.reportDir}/stats
      @reviewPRQuery {
        path_regexp review_index ^/(?:repos/[a-z][a-z0-9_-]*/)?reviews/$
        vars_regexp review_pr {query.pr} ^[1-9][0-9]{0,18}$
      }
      rewrite @reviewPRQuery {re.review_index.0}pr-{re.review_pr.0}.html

      @reviewPRPath path_regexp ^(/(?:repos/[a-z][a-z0-9_-]*/)?reviews/)pr=([1-9][0-9]{0,18})$
      rewrite @reviewPRPath {re.reviewPRPath.1}pr-{re.reviewPRPath.2}.html

      encode zstd gzip
      header {
        Content-Security-Policy "${csp.interactive}"
        X-Content-Type-Options nosniff
        Cache-Control "no-cache"
      }
      file_server
    }

    redir /report /report/
    redir /report/ /traces/
    handle_path /report/* {
      root * ${ralph.reportDir}/reports
      header {
        Content-Security-Policy "${csp.interactive}"
        X-Content-Type-Options nosniff
      }
      file_server
    }

    redir /formal /formal/
    handle_path /formal/* {
      root * ${ralph.reportDir}/formal
      header {
        Content-Security-Policy "${csp.static}"
        X-Content-Type-Options nosniff
        Cache-Control "no-cache"
      }
      file_server
    }

    handle_path /fonts/* {
      root * ${ralph.package}/share/ralph-service/fonts
      header {
        X-Content-Type-Options nosniff
        Cache-Control "public, max-age=604800"
      }
      file_server
    }

    handle /feedback/* {
      reverse_proxy ${ralphUpstream}
    }

    redir /traces /traces/
    handle_path /traces/* {
      root * ${ralph.reportDir}
      header X-Content-Type-Options nosniff
      @history path_regexp ralph_history ${historyPattern}
      header @history Content-Security-Policy "${csp.interactive}"
      @report not path_regexp ${historyPattern}
      header @report Content-Security-Policy "${csp.static}"
      file_server
    }

    @ralph_webhook {
      method POST
      path /webhooks/forgejo
    }
    handle @ralph_webhook {
      reverse_proxy ${ralphUpstream}
    }

    @ralph_badge {
      method GET
      path_regexp ^/assets/bitcoin/bitcoin/[1-9][0-9]{0,18}\.png$
    }
    handle @ralph_badge {
      reverse_proxy ${ralphUpstream}
    }
  ''
  + lib.optionalString (ralph.repositories ? gui) ''

    @guiWebhook {
      method POST
      path /webhooks/gui-qml
    }
    handle @guiWebhook {
      rewrite * /webhooks/forgejo/gui
      reverse_proxy ${ralphUpstream}
    }
    @guiBadge {
      method GET
      path_regexp ^/assets/bitcoin-core/gui-qml/[1-9][0-9]{0,18}\.png$
    }
    handle @guiBadge {
      reverse_proxy ${ralphUpstream}
    }
    redir /gui-qml/stats /stats/repos/gui/
    handle_path /gui-qml/stats/* {
      redir * /stats/repos/gui{uri}
    }
    redir /gui-qml/traces /traces/gui/
    handle_path /gui-qml/traces/* {
      redir * /traces/gui{uri}
    }
  ''
  + lib.optionalString (ralph.repositories ? fork) ''

    @forkWebhook {
      method POST
      path /webhooks/willcl-ark/bitcoin
    }
    handle @forkWebhook {
      rewrite * /webhooks/github/fork
      reverse_proxy ${ralphUpstream}
    }
  ''
  + ''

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
}
