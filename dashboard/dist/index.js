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

  var EVIDENCE_COPY = {
    measured: {
      label: "Measured",
      message: "Bounded aggregate evidence snapshot for this source.",
    },
    partial: {
      label: "Partial",
      message: "Bounded aggregate evidence snapshot; displayed values may be incomplete.",
    },
    unavailable: {
      label: "Unavailable",
      message: "No measured values are available for this source.",
    },
  };

  function evidenceState(source) {
    if (!source || source.available !== true) return "unavailable";
    return source.error ? "partial" : "measured";
  }

  function delegationWindow(days) {
    var projected = Number(days);
    if (!Number.isInteger(projected) || projected < 1 || projected > 3650) return "";
    return (
      " Delegation window: " +
      projected.toLocaleString() +
      (projected === 1 ? " day." : " days.")
    );
  }

  function EvidenceStatus(props) {
    var state = EVIDENCE_COPY[props.state] ? props.state : "unavailable";
    var copy = EVIDENCE_COPY[state];
    return h(
      "p",
      {
        className: "developer-org-evidence-status",
        "data-evidence-state": state,
      },
      h(
        "strong",
        null,
        copy.label + ": " + copy.message + delegationWindow(props.windowDays)
      )
    );
  }

  function Metric(props) {
    var unavailable = props.state === "unavailable";
    var detail = unavailable ? "Not measured" : props.detail;
    return h(
      "div",
      { className: "developer-org-metric" },
      h("span", { className: "developer-org-label" }, props.label),
      h(
        "strong",
        null,
        unavailable ? "Unavailable" : number(props.value).toLocaleString()
      ),
      detail
        ? h("small", { className: "developer-org-muted" }, detail)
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
    var delegates = summary.telemetry.delegates || {};
    var standalone = summary.telemetry.standalone_runs || {};
    var quota = summary.telemetry.codex_quota || {};
    var labels = roleIndex(pack);
    var roleSessions = delegates.role_sessions || {};
    var roleRuns = standalone.role_runs || {};
    var delegateState = evidenceState(delegates);
    var standaloneState = evidenceState(standalone);
    var quotaState = evidenceState(quota);
    var models = quotaState === "unavailable" ? [] : list(quota.models);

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
          state: delegateState,
        }),
        h(Metric, {
          label: "Active delegated sessions",
          value: delegates.active_child_sessions,
          detail: number(delegates.unmapped_child_sessions) + " unmapped",
          state: delegateState,
        }),
        h(Metric, {
          label: "Successful standalone runs",
          value: standalone.counts && standalone.counts.succeeded,
          detail: number(standalone.counts && standalone.counts.failed) + " failed",
          state: standaloneState,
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
          h(EvidenceStatus, {
            state: delegateState,
            windowDays: delegates.window_days,
          }),
          delegateState === "unavailable"
            ? h(
                "p",
                { className: "developer-org-muted" },
                "Delegated role totals are unavailable."
              )
            : Object.keys(roleSessions).length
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
            : h(
                "p",
                { className: "developer-org-muted" },
                delegateState === "partial"
                  ? "No delegated role rows were included in the partial result."
                  : "Measured: 0 delegated role sessions."
              )
        ),
        h(
          "div",
          { className: "developer-org-evidence" },
          h("h4", null, "Standalone runs by role"),
          h(EvidenceStatus, { state: standaloneState }),
          standaloneState === "unavailable"
            ? h(
                "p",
                { className: "developer-org-muted" },
                "Standalone role totals are unavailable."
              )
            : Object.keys(roleRuns).length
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
            : h(
                "p",
                { className: "developer-org-muted" },
                standaloneState === "partial"
                  ? "No standalone role rows were included in the partial result."
                  : "Measured: 0 standalone role runs."
              )
        )
      ),
      h(
        "div",
        { className: "developer-org-quota" },
        h("h4", null, "Quota snapshot (requested by default)"),
        h(EvidenceStatus, { state: quotaState }),
        quotaState === "unavailable"
          ? h(
              "p",
              { className: "developer-org-muted" },
              "Quota values are unavailable."
            )
          : models.length
          ? models.map(function (model) {
              var rawRemaining =
                model && model.primary && model.primary.remaining_percent;
              var remaining =
                rawRemaining === null || rawRemaining === undefined
                  ? null
                  : Number(rawRemaining);
              if (remaining !== null && !Number.isFinite(remaining)) remaining = null;
              return h(
                "div",
                { className: "developer-org-row", key: model.model },
                h("span", null, model.model || "Model"),
                h(
                  "strong",
                  null,
                  remaining === null
                    ? "Not measured"
                    : Math.round(remaining) + "% remaining"
                )
              );
            })
          : h(
              "p",
              { className: "developer-org-muted" },
              quotaState === "partial"
                ? "No quota models were included in the partial result."
                : "Measured: 0 quota models."
            )
      )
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

    function reload() {
      setReloadToken(function (value) {
        return value + 1;
      });
    }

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
        h(
          "div",
          { className: "developer-org-error" },
          h("p", null, "Organisation data is unavailable."),
          h(
            "p",
            null,
            "Run the selected-pack verifier and check the plugin configuration, then retry."
          ),
          h(
            "button",
            {
              className: "developer-org-button",
              type: "button",
              onClick: reload,
            },
            "Retry"
          )
        )
      );
    }
    return h(LoadedPage, {
      summary: view.summary,
      onReload: reload,
    });
  }

  registry.register("developer-org-plugin", DeveloperOrganisationPage);
})();
