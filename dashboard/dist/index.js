(function () {
  "use strict";

  var SDK = window.__HERMES_PLUGIN_SDK__;
  var registry = window.__HERMES_PLUGINS__;
  if (!SDK || !registry) return;

  var React = SDK.React;
  var h = React.createElement;
  var useEffect = (SDK.hooks && SDK.hooks.useEffect) || React.useEffect;
  var useState = (SDK.hooks && SDK.hooks.useState) || React.useState;
  var API_URL =
    "/api/plugins/developer-org-plugin/summary?days=30&include_quota=true";

  function list(value) {
    return Array.isArray(value) ? value : [];
  }

  function number(value) {
    var parsed = Number(value || 0);
    return Number.isFinite(parsed) ? parsed : 0;
  }

  function Metric(props) {
    return h(
      "div",
      { className: "developer-org-metric" },
      h("span", { className: "developer-org-label" }, props.label),
      h("strong", null, number(props.value).toLocaleString()),
      props.detail
        ? h("small", { className: "developer-org-muted" }, props.detail)
        : null
    );
  }

  function RoleCard(props) {
    var role = props.role || {};
    return h(
      "article",
      { className: "developer-org-role" },
      h("h4", { className: "developer-org-role-label" }, role.label || "Unnamed role"),
      h("div", { className: "developer-org-role-title" }, role.title || "Role"),
      h("p", { className: "developer-org-muted" }, role.summary || "")
    );
  }

  function Section(props) {
    var section = props.section || {};
    return h(
      "section",
      { className: "developer-org-section" },
      h("h3", { className: "developer-org-section-title" }, section.label || "Section"),
      h(
        "div",
        { className: "developer-org-role-grid" },
        list(section.roles).map(function (role) {
          return h(RoleCard, { key: role.id || role.label, role: role });
        })
      )
    );
  }

  function roleIndex(pack) {
    var result = {};
    var organisation = pack.organization || {};
    var lead = organisation.lead || {};
    if (lead.id) result[lead.id] = lead.label || lead.id;
    list(organisation.sections).forEach(function (section) {
      list(section.roles).forEach(function (role) {
        if (role.id) result[role.id] = role.label || role.id;
      });
    });
    result.unmapped = "Unmapped";
    return result;
  }

  function TelemetryPanel(props) {
    var summary = props.summary;
    var pack = summary.pack;
    var delegates = summary.telemetry.delegates;
    var standalone = summary.telemetry.standalone_runs;
    var quota = summary.telemetry.codex_quota;
    var labels = roleIndex(pack);
    var roleSessions = delegates.role_sessions || {};
    var roleRuns = standalone.role_runs || {};
    var models = list(quota && quota.models);

    return h(
      "section",
      { className: "developer-org-panel" },
      h("h3", { className: "developer-org-section-title" }, "Aggregate telemetry"),
      h(
        "div",
        { className: "developer-org-metric-grid" },
        h(Metric, {
          label: "Delegate calls",
          value: delegates.delegate_calls,
          detail: number(delegates.child_sessions) + " child sessions",
        }),
        h(Metric, {
          label: "Active delegated sessions",
          value: delegates.active_child_sessions,
          detail: number(delegates.unmapped_child_sessions) + " unmapped",
        }),
        h(Metric, {
          label: "Successful standalone runs",
          value: standalone.counts && standalone.counts.succeeded,
          detail: number(standalone.counts && standalone.counts.failed) + " failed",
        }),
        h(Metric, {
          label: "Pack assets",
          value: Object.keys(pack.assets || {}).length,
          detail: "validated files",
        })
      ),
      h(
        "div",
        { className: "developer-org-evidence-grid" },
        h(
          "div",
          { className: "developer-org-evidence" },
          h("h4", null, "Delegated sessions by role"),
          Object.keys(roleSessions).length
            ? Object.keys(roleSessions)
                .sort()
                .map(function (roleId) {
                  return h(
                    "div",
                    { className: "developer-org-row", key: "delegate-" + roleId },
                    h("span", null, labels[roleId] || "Mapped role"),
                    h("strong", null, number(roleSessions[roleId]).toLocaleString())
                  );
                })
            : h("p", { className: "developer-org-muted" }, "No aggregate delegation evidence yet.")
        ),
        h(
          "div",
          { className: "developer-org-evidence" },
          h("h4", null, "Standalone runs by role"),
          Object.keys(roleRuns).length
            ? Object.keys(roleRuns)
                .sort()
                .map(function (roleId) {
                  var value = roleRuns[roleId] || {};
                  return h(
                    "div",
                    { className: "developer-org-row", key: "run-" + roleId },
                    h("span", null, labels[roleId] || "Mapped role"),
                    h("strong", null, number(value.total).toLocaleString())
                  );
                })
            : h("p", { className: "developer-org-muted" }, "No standalone run manifests yet.")
        )
      ),
      models.length
        ? h(
            "div",
            { className: "developer-org-quota" },
            h("h4", null, "Optional quota snapshot"),
            models.map(function (model) {
              var remaining = model.primary && model.primary.remaining_percent;
              return h(
                "div",
                { className: "developer-org-row", key: model.model },
                h("span", null, model.model || "Model"),
                h("strong", null, Math.round(number(remaining)) + "% remaining")
              );
            })
          )
        : null
    );
  }

  function fetchHeaderAsset(assetName) {
    var assetPath =
      "/api/plugins/developer-org-plugin/assets/" + encodeURIComponent(assetName);
    return SDK.authedFetch(assetPath, { cache: "no-store" })
      .then(function (response) {
        if (!response.ok) throw new Error("asset unavailable");
        return response.blob();
      })
      .then(function (blob) {
        return URL.createObjectURL(blob);
      });
  }

  function revokeObjectUrl(objectUrl) {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
  }

  function LoadedPage(props) {
    var summary = props.summary;
    var pack = summary.pack;
    var lead = pack.organization.lead;
    var sections = pack.organization.sections;
    var links = pack.links;
    var theme = pack.theme || {};
    var headerAsset = pack.theme.header_asset;
    var headerAssetMetadata = headerAsset && pack.assets[headerAsset];
    var assetState = useState(null);
    var headerAssetUrl = assetState[0];
    var setHeaderAssetUrl = assetState[1];

    useEffect(
      function () {
        var active = true;
        var objectUrl = null;
        setHeaderAssetUrl(null);
        if (!headerAssetMetadata) {
          return function () {
            active = false;
          };
        }
        fetchHeaderAsset(headerAsset)
          .then(function (nextObjectUrl) {
            objectUrl = nextObjectUrl;
            if (active) setHeaderAssetUrl(nextObjectUrl);
            else revokeObjectUrl(nextObjectUrl);
          })
          .catch(function () {
            if (active) setHeaderAssetUrl(null);
          });
        return function () {
          active = false;
          revokeObjectUrl(objectUrl);
        };
      },
      [headerAsset, summary]
    );

    return h(
      "main",
      {
        className: "developer-org-root",
        "data-density": theme.density || "comfortable",
        "data-accent": theme.accent || "primary",
      },
      h(
        "header",
        { className: "developer-org-header" },
        headerAssetUrl
          ? h("img", {
              className: "developer-org-header-asset",
              src: headerAssetUrl,
              alt: "",
              "aria-hidden": true,
            })
          : null,
        h(
          "div",
          null,
          h("div", { className: "developer-org-kicker" }, "Configured organisation pack"),
          h("h2", { className: "developer-org-title" }, pack.label)
        ),
        h(
          "button",
          {
            className: "developer-org-button",
            type: "button",
            onClick: props.onReload,
          },
          "Refresh"
        )
      ),
      h(
        "article",
        { className: "developer-org-lead" },
        h("div", { className: "developer-org-kicker" }, "Lead"),
        h("h3", { className: "developer-org-section-title" }, lead.label),
        h("div", { className: "developer-org-role-title" }, lead.title),
        h("p", { className: "developer-org-muted" }, lead.summary)
      ),
      h(TelemetryPanel, { summary: summary }),
      h(
        "div",
        { className: "developer-org-sections" },
        list(sections).map(function (section) {
          return h(Section, { key: section.id || section.label, section: section });
        })
      ),
      list(links).length
        ? h(
            "nav",
            { className: "developer-org-links", "aria-label": "Organisation links" },
            list(links).map(function (link) {
              return h(
                "a",
                {
                  key: link.url,
                  href: link.url,
                  target: "_blank",
                  rel: "noreferrer",
                },
                link.label
              );
            })
          )
        : null
    );
  }

  function DeveloperOrganisationPage() {
    var state = useState({ loading: true, summary: null, error: false });
    var view = state[0];
    var setView = state[1];
    var reloadState = useState(0);
    var reloadToken = reloadState[0];
    var setReloadToken = reloadState[1];

    useEffect(
      function () {
        var cancelled = false;
        setView(function (previous) {
          return { loading: true, summary: previous.summary, error: false };
        });
        SDK.fetchJSON(API_URL, { cache: "no-store" })
          .then(function (summary) {
            if (!cancelled) setView({ loading: false, summary: summary, error: false });
          })
          .catch(function () {
            if (!cancelled) setView({ loading: false, summary: null, error: true });
          });
        return function () {
          cancelled = true;
        };
      },
      [reloadToken]
    );

    if (view.loading && !view.summary) {
      return h("main", { className: "developer-org-root" }, "Loading organisation…");
    }
    if (view.error || !view.summary) {
      return h(
        "main",
        { className: "developer-org-root" },
        h("div", { className: "developer-org-error" }, "Organisation data is unavailable.")
      );
    }
    return h(LoadedPage, {
      summary: view.summary,
      onReload: function () {
        setReloadToken(function (value) {
          return value + 1;
        });
      },
    });
  }

  registry.register("developer-org-plugin", DeveloperOrganisationPage);
})();
