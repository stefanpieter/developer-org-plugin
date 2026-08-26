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

  function display(value, fallback) {
    return typeof value === "string" && value ? value : fallback || "";
  }

  function formatChecked(value) {
    var parsed = Number(value);
    if (!Number.isFinite(parsed) || parsed <= 0) return "Not checked";
    return new Date(parsed).toLocaleTimeString();
  }

  function Badge(props) {
    return h(
      "span",
      { className: "developer-org-badge", "data-tone": props.tone || "secondary" },
      props.children
    );
  }

  function DetailGroup(props) {
    var values = list(props.values);
    if (!values.length) return null;
    return h(
      "div",
      { className: "developer-org-subsection" },
      h("div", { className: "developer-org-subsection-title" }, props.title),
      props.list
        ? h(
            "ul",
            { className: "developer-org-list" },
            values.map(function (value, index) {
              return h("li", { key: props.title + "-" + index }, value);
            })
          )
        : h(
            "div",
            { className: "developer-org-chip-row" },
            values.map(function (value, index) {
              return h(Badge, { key: props.title + "-" + index }, value);
            })
          )
    );
  }

  function runtimeChips(policy) {
    var runtime = policy || {};
    var values = [];
    [
      ["Default execution mode", runtime.default_execution_mode],
      ["Worktree strategy", runtime.worktree_strategy],
      ["Context length policy", runtime.context_length_policy],
      ["Context policy", runtime.context_policy],
    ].forEach(function (entry) {
      if (typeof entry[1] === "string" && entry[1]) {
        values.push(entry[0] + ": " + entry[1]);
      }
    });
    list(runtime.allowed_execution_modes).forEach(function (value) {
      var labelled = "Allowed execution mode: " + value;
      if (typeof value === "string" && value && values.indexOf(labelled) === -1) {
        values.push(labelled);
      }
    });
    if (typeof runtime.side_effects_allowed === "boolean") {
      values.push("Side effects allowed: " + (runtime.side_effects_allowed ? "yes" : "no"));
    }
    return values;
  }

  function RoleCard(props) {
    var role = props.role || {};
    var Heading = props.lead ? "h2" : "h4";
    var facts = [];
    if (role.reports_to) facts.push(["Reports to", role.reports_to]);
    if (role.activation) facts.push(["Activation", role.activation]);
    return h(
      "article",
      {
        className: props.lead
          ? "developer-org-role developer-org-role-lead"
          : "developer-org-role",
      },
      h(
        "div",
        { className: "developer-org-role-head" },
        h(
          "div",
          null,
          h(Heading, { className: "developer-org-role-label" }, display(role.label, "Unnamed role")),
          h(
            "div",
            { className: "developer-org-role-title" },
            display(role.position, display(role.title, "Role"))
          )
        ),
        role.model ? h(Badge, { tone: "primary" }, role.model) : null
      ),
      h(
        "p",
        { className: "developer-org-role-body" },
        display(role.mission, display(role.summary, "No mission statement declared."))
      ),
      facts.length
        ? h(
            "div",
            { className: "developer-org-role-facts" },
            facts.map(function (fact) {
              return h(
                "div",
                { className: "developer-org-fact", key: fact[0] },
                h("span", null, fact[0]),
                fact[1]
              );
            })
          )
        : null,
      h(DetailGroup, {
        title: "Core responsibilities",
        values: role.responsibilities,
        list: true,
      }),
      h(DetailGroup, { title: "Tool / focus lane", values: role.tool_focus }),
      h(DetailGroup, { title: "Invoke for", values: role.invoke_for }),
      h(DetailGroup, {
        title: "Runtime policy",
        values: runtimeChips(role.runtime_policy),
      })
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

  function OverviewCard(props) {
    var pack = props.pack || {};
    var organization = pack.organization || {};
    var overview = organization.overview || {};
    var steps = list(organization.workflow_steps);
    var levels = list(organization.verification_levels);
    var counts = pack.counts || {};
    return h(
      "section",
      { className: "developer-org-card developer-org-overview" },
      h(
        "div",
        { className: "developer-org-card-header developer-org-overview-head" },
        h(
          "div",
          { className: "developer-org-title-wrap" },
          h("div", { className: "developer-org-kicker" }, display(pack.label, "Organisation pack")),
          h(
            "h1",
            { className: "developer-org-title" },
            display(overview.title, "Hermes agent org chart")
          ),
          h(
            "p",
            { className: "developer-org-muted" },
            display(
              overview.description,
              "A pack-backed view of organisation roles, reporting lanes and verification policy."
            )
          )
        ),
        list(overview.badges).length
          ? h(
              "div",
              { className: "developer-org-chip-row" },
              list(overview.badges).map(function (badge, index) {
                return h(Badge, { key: "overview-badge-" + index }, badge);
              })
            )
          : null
      ),
      h(
        "div",
        { className: "developer-org-overview-grid" },
        h(
          "div",
          { className: "developer-org-overview-column" },
          h("h2", { className: "developer-org-section-title" }, "Workflow"),
          steps.length
            ? h(
                "div",
                { className: "developer-org-step-grid" },
                steps.map(function (step, index) {
                  return h(
                    "div",
                    { className: "developer-org-step", key: "workflow-" + index },
                    h(
                      "span",
                      { className: "developer-org-index", "aria-hidden": true },
                      ("0" + (index + 1)).slice(-2)
                    ),
                    h("span", null, step)
                  );
                })
              )
            : h(
                "p",
                { className: "developer-org-muted" },
                "No workflow steps are declared by this pack."
              )
        ),
        h(
          "div",
          { className: "developer-org-overview-column" },
          h("h2", { className: "developer-org-section-title" }, "Verification levels"),
          levels.length
            ? h(
                "div",
                { className: "developer-org-verification-grid" },
                levels.map(function (level) {
                  return h(
                    "article",
                    { className: "developer-org-verification", key: level.id || level.label },
                    h("strong", { className: "developer-org-verification-id" }, display(level.id, "V?")),
                    h("div", { className: "developer-org-verification-label" }, display(level.label, "Verification")),
                    h("p", { className: "developer-org-muted" }, display(level.detail, ""))
                  );
                })
              )
            : h(
                "p",
                { className: "developer-org-muted" },
                "No verification levels are declared by this pack."
              ),
          h(
            "div",
            { className: "developer-org-registry" },
            h(
              "div",
              { className: "developer-org-registry-head" },
              h("h2", { className: "developer-org-section-title" }, "Registry status"),
              h(
                "button",
                {
                  className: "developer-org-button",
                  type: "button",
                  onClick: props.onReload,
                  disabled: props.loading === true,
                },
                props.loading ? "Reloading…" : "Reload registry"
              )
            ),
            h("div", { className: "developer-org-status-line" }, h("span", null, "Roles"), h("strong", null, number(counts.roles).toLocaleString())),
            h("div", { className: "developer-org-status-line" }, h("span", null, "Sections"), h("strong", null, number(counts.sections).toLocaleString())),
            h("div", { className: "developer-org-status-line" }, h("span", null, "Source"), h("strong", null, "Authenticated pack API")),
            h("div", { className: "developer-org-status-line" }, h("span", null, "Last checked"), h("strong", null, formatChecked(props.lastCheckedAt)))
          )
        )
      )
    );
  }

  function LeadCard(props) {
    return h(
      "div",
      { className: "developer-org-lead-wrap" },
      h(
        "section",
        { className: "developer-org-lead", "aria-label": "Organisation lead" },
        h("div", { className: "developer-org-kicker" }, "Lead"),
        h(RoleCard, { role: props.role, lead: true })
      )
    );
  }

  function ConnectorBlock(props) {
    var sections = list(props.sections);
    if (!sections.length) return null;
    return h(
      "div",
      { className: "developer-org-connectors", "aria-hidden": true },
      h("div", { className: "developer-org-connector-stem" }),
      h("div", { className: "developer-org-connector-bus" }),
      h(
        "div",
        { className: "developer-org-connector-grid" },
        sections.map(function (section) {
          return h(
            "div",
            { className: "developer-org-connector-node", key: "connector-" + section.id },
            h("div", { className: "developer-org-connector-stem" }),
            h(
              "div",
              { className: "developer-org-lane-pill" },
              display(section.lane, display(section.label, "Section"))
            )
          );
        })
      )
    );
  }

  function OrganisationSection(props) {
    var section = props.section || {};
    var roles = list(section.roles);
    var open = props.open !== false;
    var sectionId = display(section.id, display(section.label, "section"));
    return h(
      "section",
      { className: "developer-org-section" },
      h(
        "button",
        {
          className: "developer-org-section-toggle",
          type: "button",
          "aria-expanded": open,
          "aria-controls": "developer-org-section-" + sectionId,
          "data-section-id": sectionId,
          onClick: function () {
            props.onToggle(sectionId);
          },
        },
        h(
          "span",
          { className: "developer-org-section-heading" },
          h("span", { className: "developer-org-section-title" }, display(section.label, "Section")),
          section.description
            ? h("span", { className: "developer-org-muted" }, section.description)
            : null
        ),
        h(
          "span",
          { className: "developer-org-section-meta" },
          section.lane ? h(Badge, null, section.lane) : null,
          h(Badge, null, roles.length.toLocaleString() + (roles.length === 1 ? " role" : " roles")),
          h(Badge, { tone: "outline" }, open ? "Collapse ↑" : "Expand ↓")
        )
      ),
      open
        ? h(
            "div",
            {
              className: "developer-org-section-content",
              id: "developer-org-section-" + sectionId,
            },
            h(
              "div",
              { className: "developer-org-reports-up" },
              "Reports upward into ",
              display(props.leadLabel, "Lead")
            ),
            roles.length
              ? h(
                  "div",
                  { className: "developer-org-role-grid" },
                  roles.map(function (role) {
                    return h(RoleCard, { key: role.id || role.label, role: role });
                  })
                )
              : h("p", { className: "developer-org-muted" }, "No roles are declared in this section.")
          )
        : null
    );
  }

  function AliasPanel(props) {
    var organization = props.organization || {};
    var labels = props.labels || {};
    var aliases = list(organization.role_aliases);
    var proposals = list(organization.proposed_capabilities);
    return h(
      "section",
      { className: "developer-org-card developer-org-alias-panel" },
      h(
        "div",
        { className: "developer-org-card-header" },
        h(
          "h2",
          { className: "developer-org-section-title" },
          "Approved role aliases & proposed capability additions"
        ),
        h(
          "p",
          { className: "developer-org-muted" },
          "Pack-declared aliases and proposed additions remain visible without changing runtime policy."
        )
      ),
      h(
        "div",
        { className: "developer-org-alias-grid" },
        aliases.map(function (group) {
          return h(
            "article",
            { className: "developer-org-alias-row", key: group.role_id },
            h("strong", null, labels[group.role_id] || "Mapped role"),
            h("span", { className: "developer-org-alias-arrow", "aria-hidden": true }, "→"),
            h("span", null, list(group.aliases).join(", "))
          );
        }),
        proposals.map(function (proposal, index) {
          return h(
            "article",
            { className: "developer-org-proposal-row", key: "proposal-" + index },
            h("strong", null, display(proposal.name, "Proposed capability")),
            h("span", null, display(proposal.detail, ""))
          );
        }),
        !aliases.length && !proposals.length
          ? h(
              "p",
              { className: "developer-org-muted" },
              "No aliases or proposed capabilities are declared by this pack."
            )
          : null
      )
    );
  }

  function InvokeMatrixPanel(props) {
    var rows = list(props.organization && props.organization.invoke_matrix);
    var labels = props.labels || {};
    return h(
      "section",
      { className: "developer-org-card developer-org-invoke-panel" },
      h(
        "div",
        { className: "developer-org-card-header" },
        h("h2", { className: "developer-org-section-title" }, "Invoke matrix"),
        h(
          "p",
          { className: "developer-org-muted" },
          "Pack-defined routing guidance for selecting primary and supporting roles."
        )
      ),
      rows.length
        ? h(
            "div",
            { className: "developer-org-invoke-grid" },
            rows.map(function (row, index) {
              var supporting = list(row.supporting_role_ids).map(function (roleId) {
                return labels[roleId] || "Mapped role";
              });
              return h(
                "article",
                { className: "developer-org-invoke-row", key: "invoke-" + index },
                h("div", { className: "developer-org-label" }, "Trigger"),
                h("p", null, display(row.trigger, "")),
                h("div", { className: "developer-org-label" }, "Primary"),
                h("strong", null, labels[row.primary_role_id] || "Mapped role"),
                h("div", { className: "developer-org-label" }, "Supporting"),
                h("span", null, supporting.length ? supporting.join(", ") : "None declared"),
                h("div", { className: "developer-org-label" }, "Verification"),
                h("span", null, display(row.verification, ""))
              );
            })
          )
        : h(
            "p",
            { className: "developer-org-card-content developer-org-muted" },
            "No invoke guidance is declared by this pack."
          )
    );
  }

  function OrganisationView(props) {
    var summary = props.summary || {};
    var pack = summary.pack || {};
    var organization = pack.organization || {};
    var lead = pack.organization.lead || {};
    var sections = pack.organization.sections || [];
    var links = pack.links || [];
    var theme = pack.theme || {};
    var labels = roleIndex(pack);
    var headerAssetUrl = props.headerAssetUrl;
    return h(
      "main",
      {
        className: "developer-org-root",
        "data-density": theme.density || "comfortable",
        "data-accent": theme.accent || "primary",
      },
      headerAssetUrl
        ? h("img", {
            className: "developer-org-header-asset",
            src: headerAssetUrl,
            alt: "",
            "aria-hidden": true,
          })
        : null,
      h(OverviewCard, {
        pack: pack,
        onReload: props.onReload,
        loading: props.loading,
        lastCheckedAt: props.lastCheckedAt,
      }),
      h(TelemetryPanel, { summary: summary }),
      h(LeadCard, { role: lead }),
      h(ConnectorBlock, { sections: sections }),
      h(
        "div",
        { className: "developer-org-sections" },
        list(sections).map(function (section) {
          var open = Object.prototype.hasOwnProperty.call(props.openSections || {}, section.id)
            ? props.openSections[section.id]
            : true;
          return h(OrganisationSection, {
            key: section.id || section.label,
            section: section,
            open: open,
            onToggle: props.onToggleSection,
            leadLabel: lead.label,
          });
        })
      ),
      h(AliasPanel, { organization: organization, labels: labels }),
      h(InvokeMatrixPanel, { organization: organization, labels: labels }),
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
    var headerAsset = pack.theme.header_asset;
    var headerAssetMetadata = headerAsset && pack.assets[headerAsset];
    var assetState = useState(null);
    var headerAssetUrl = assetState[0];
    var setHeaderAssetUrl = assetState[1];
    var openState = useState({});
    var openSections = openState[0];
    var setOpenSections = openState[1];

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

    function toggleSection(sectionId) {
      setOpenSections(function (previous) {
        var current = previous || {};
        var next = Object.assign({}, current);
        next[sectionId] = Object.prototype.hasOwnProperty.call(current, sectionId)
          ? !current[sectionId]
          : false;
        return next;
      });
    }

    return h(OrganisationView, {
      summary: summary,
      openSections: openSections,
      onToggleSection: toggleSection,
      onReload: props.onReload,
      loading: props.loading,
      lastCheckedAt: props.lastCheckedAt,
      headerAssetUrl: headerAssetUrl,
    });
  }

  function DeveloperOrganisationPage() {
    var state = useState({
      loading: true,
      summary: null,
      error: false,
      lastCheckedAt: null,
    });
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
          return {
            loading: true,
            summary: previous.summary,
            error: false,
            lastCheckedAt: previous.lastCheckedAt,
          };
        });
        SDK.fetchJSON(API_URL, { cache: "no-store" })
          .then(function (summary) {
            if (!cancelled) {
              setView({
                loading: false,
                summary: summary,
                error: false,
                lastCheckedAt: Date.now(),
              });
            }
          })
          .catch(function () {
            if (!cancelled) {
              setView(function (previous) {
                return {
                  loading: false,
                  summary: null,
                  error: true,
                  lastCheckedAt: previous.lastCheckedAt,
                };
              });
            }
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
      loading: view.loading,
      lastCheckedAt: view.lastCheckedAt,
    });
  }

  registry.register("developer-org-plugin", DeveloperOrganisationPage);
})();
