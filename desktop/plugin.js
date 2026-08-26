import {
  host,
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  ScrollArea,
  useQuery,
  useValue,
} from "@hermes/plugin-sdk";
import { useState } from "react";
import { jsx, jsxs } from "react/jsx-runtime";

const VERSION = "0.1.1";

function list(value) {
  return Array.isArray(value) ? value : [];
}

function count(value) {
  const parsed = Number(value || 0);
  return Number.isFinite(parsed) ? parsed : 0;
}

const EVIDENCE_COPY = {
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
  const projected = Number(days);
  if (!Number.isInteger(projected) || projected < 1 || projected > 3650) return "";
  return ` Delegation window: ${projected.toLocaleString()} ${
    projected === 1 ? "day." : "days."
  }`;
}

function EvidenceStatus({ state, windowDays }) {
  const projected = EVIDENCE_COPY[state] ? state : "unavailable";
  const copy = EVIDENCE_COPY[projected];
  return jsx("div", {
    className: "mt-2 rounded border p-2 text-xs",
    style: {
      borderColor: "var(--ui-stroke-secondary)",
      color: "var(--ui-text-secondary)",
    },
    "data-evidence-state": projected,
    children: `${copy.label}: ${copy.message}${delegationWindow(windowDays)}`,
  });
}

function summaryQueryKey(connectionIdentity, profileIdentity) {
  const connection =
    typeof connectionIdentity === "string" ? connectionIdentity.trim() : "";
  const profile =
    typeof profileIdentity === "string" ? profileIdentity.trim() : "";
  return [
    "developer-org-plugin",
    "summary",
    connection || "local",
    profile || "default",
  ];
}

function display(value, fallback = "") {
  return typeof value === "string" && value ? value : fallback;
}

function formatChecked(value) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed <= 0) return "Not checked";
  return new Date(parsed).toLocaleTimeString();
}

function Badge({ children, primary = false }) {
  return jsx("span", {
    className: "inline-flex max-w-full rounded-full border px-2 py-1 text-xs",
    style: {
      borderColor: primary ? "var(--ui-accent)" : "var(--ui-stroke-secondary)",
      color: primary ? "var(--ui-text-primary)" : "var(--ui-text-secondary)",
    },
    children,
  });
}

function DetailGroup({ title, values, asList = false }) {
  const projected = list(values);
  if (!projected.length) return null;
  return jsxs("div", {
    className: "mt-3",
    children: [
      jsx("div", {
        className: "mb-1 text-xs font-medium uppercase tracking-wide",
        style: { color: "var(--ui-text-secondary)" },
        children: title,
      }),
      asList
        ? jsx("ul", {
            className: "grid list-disc gap-1 pl-5 text-sm",
            style: { color: "var(--ui-text-secondary)" },
            children: projected.map((value, index) =>
              jsx("li", { children: value }, `${title}-${index}`)
            ),
          })
        : jsx("div", {
            className: "flex flex-wrap gap-1",
            children: projected.map((value, index) =>
              jsx(Badge, { children: value }, `${title}-${index}`)
            ),
          }),
    ],
  });
}

function runtimeChips(policy) {
  const runtime = policy || {};
  const values = [
    ["Default execution mode", runtime.default_execution_mode],
    ["Worktree strategy", runtime.worktree_strategy],
    ["Context length policy", runtime.context_length_policy],
    ["Context policy", runtime.context_policy],
  ]
    .filter(([, value]) => typeof value === "string" && value)
    .map(([label, value]) => `${label}: ${value}`);
  list(runtime.allowed_execution_modes).forEach((value) => {
    const labelled = `Allowed execution mode: ${value}`;
    if (typeof value === "string" && value && !values.includes(labelled)) {
      values.push(labelled);
    }
  });
  if (typeof runtime.side_effects_allowed === "boolean") {
    values.push(`Side effects allowed: ${runtime.side_effects_allowed ? "yes" : "no"}`);
  }
  return values;
}

function RoleCard({ role = {}, lead = false }) {
  const facts = [];
  if (role.reports_to) facts.push(["Reports to", role.reports_to]);
  if (role.activation) facts.push(["Activation", role.activation]);
  const Heading = lead ? "h2" : "h4";
  return jsxs("article", {
    className: lead ? "rounded-lg p-1" : "rounded-lg border p-3",
    style: lead ? undefined : { borderColor: "var(--ui-stroke-secondary)" },
    children: [
      jsxs("div", {
        className: "flex flex-wrap items-start justify-between gap-2",
        children: [
          jsxs("div", {
            children: [
              jsx(Heading, {
                className: "font-medium",
                children: display(role.label, "Unnamed role"),
              }),
              jsx("div", {
                className: "mt-0.5 text-xs uppercase tracking-wide",
                style: { color: "var(--ui-text-secondary)" },
                children: display(role.position, display(role.title, "Role")),
              }),
            ],
          }),
          role.model ? jsx(Badge, { primary: true, children: role.model }) : null,
        ],
      }),
      jsx("p", {
        className: "mt-2 text-sm leading-relaxed",
        style: { color: "var(--ui-text-secondary)" },
        children: display(
          role.mission,
          display(role.summary, "No mission statement declared.")
        ),
      }),
      facts.length
        ? jsx("div", {
            className: "mt-3 grid gap-2 sm:grid-cols-2",
            children: facts.map(([label, value]) =>
              jsxs(
                "div",
                {
                  className: "rounded border p-2 text-xs",
                  style: { borderColor: "var(--ui-stroke-secondary)" },
                  children: [
                    jsx("span", {
                      className: "block uppercase tracking-wide",
                      style: { color: "var(--ui-text-secondary)" },
                      children: label,
                    }),
                    jsx("span", { className: "mt-1 block", children: value }),
                  ],
                },
                label
              )
            ),
          })
        : null,
      jsx(DetailGroup, {
        title: "Core responsibilities",
        values: role.responsibilities,
        asList: true,
      }),
      jsx(DetailGroup, { title: "Tool / focus lane", values: role.tool_focus }),
      jsx(DetailGroup, { title: "Invoke for", values: role.invoke_for }),
      jsx(DetailGroup, {
        title: "Runtime policy",
        values: runtimeChips(role.runtime_policy),
      }),
    ],
  });
}

function roleIndex(pack) {
  const result = {};
  const organization = pack.organization || {};
  const lead = organization.lead || {};
  if (lead.id) result[lead.id] = lead.label || lead.id;
  list(organization.sections).forEach((section) => {
    list(section.roles).forEach((role) => {
      if (role.id) result[role.id] = role.label || role.id;
    });
  });
  result.unmapped = "Unmapped";
  return result;
}

function Metric({ label, value, detail, state }) {
  const unavailable = state === "unavailable";
  const projectedDetail = unavailable ? "Not measured" : detail;
  return jsxs("div", {
    className: "rounded border p-2",
    style: { borderColor: "var(--ui-stroke-secondary)" },
    children: [
      jsx("div", {
        className: "text-xs uppercase tracking-wide",
        style: { color: "var(--ui-text-secondary)" },
        children: label,
      }),
      jsx("strong", {
        className: "mt-1 block text-lg",
        children: unavailable ? "Unavailable" : count(value).toLocaleString(),
      }),
      projectedDetail
        ? jsx("div", {
            className: "mt-1 text-xs",
            style: { color: "var(--ui-text-secondary)" },
            children: projectedDetail,
          })
        : null,
    ],
  });
}

function OverviewCard({ pack, onReload, loading, lastCheckedAt }) {
  const organization = pack.organization || {};
  const overview = organization.overview || {};
  const steps = list(organization.workflow_steps);
  const levels = list(organization.verification_levels);
  const counts = pack.counts || {};
  return jsxs("section", {
    className: "overflow-hidden rounded-lg border",
    style: { borderColor: "var(--ui-stroke-secondary)" },
    children: [
      jsxs("header", {
        className: "flex flex-wrap items-start justify-between gap-3 border-b p-3",
        style: { borderColor: "var(--ui-stroke-secondary)" },
        children: [
          jsxs("div", {
            children: [
              jsx("div", {
                className: "text-xs uppercase tracking-wide",
                style: { color: "var(--ui-text-secondary)" },
                children: display(pack.label, "Organisation pack"),
              }),
              jsx("h1", {
                className: "mt-1 text-base font-medium",
                children: display(overview.title, "Hermes agent org chart"),
              }),
              jsx("p", {
                className: "mt-1 max-w-2xl text-sm leading-relaxed",
                style: { color: "var(--ui-text-secondary)" },
                children: display(
                  overview.description,
                  "A pack-backed view of organisation roles, reporting lanes and verification policy."
                ),
              }),
            ],
          }),
          list(overview.badges).length
            ? jsx("div", {
                className: "flex flex-wrap gap-1",
                children: list(overview.badges).map((badge, index) =>
                  jsx(Badge, { children: badge }, `overview-badge-${index}`)
                ),
              })
            : null,
        ],
      }),
      jsxs("div", {
        className: "grid gap-3 p-3 lg:grid-cols-2",
        children: [
          jsxs("div", {
            children: [
              jsx("h2", { className: "font-medium", children: "Workflow" }),
              steps.length
                ? jsx("div", {
                    className: "mt-2 grid gap-2 sm:grid-cols-2",
                    children: steps.map((step, index) =>
                      jsxs(
                        "div",
                        {
                          className: "flex gap-2 rounded border p-2 text-sm",
                          style: { borderColor: "var(--ui-stroke-secondary)" },
                          children: [
                            jsx("strong", {
                              style: { color: "var(--ui-accent)" },
                              children: String(index + 1).padStart(2, "0"),
                            }),
                            jsx("span", {
                              style: { color: "var(--ui-text-secondary)" },
                              children: step,
                            }),
                          ],
                        },
                        `workflow-${index}`
                      )
                    ),
                  })
                : jsx("p", {
                    className: "mt-2 text-sm",
                    style: { color: "var(--ui-text-secondary)" },
                    children: "No workflow steps are declared by this pack.",
                  }),
            ],
          }),
          jsxs("div", {
            children: [
              jsx("h2", { className: "font-medium", children: "Verification levels" }),
              levels.length
                ? jsx("div", {
                    className: "mt-2 grid gap-2 sm:grid-cols-2",
                    children: levels.map((level) =>
                      jsxs(
                        "article",
                        {
                          className: "rounded border p-2 text-sm",
                          style: { borderColor: "var(--ui-stroke-secondary)" },
                          children: [
                            jsx("strong", {
                              style: { color: "var(--ui-accent)" },
                              children: display(level.id, "V?"),
                            }),
                            jsx("div", {
                              className: "mt-1 font-medium",
                              children: display(level.label, "Verification"),
                            }),
                            jsx("p", {
                              className: "mt-1 text-xs leading-relaxed",
                              style: { color: "var(--ui-text-secondary)" },
                              children: display(level.detail, ""),
                            }),
                          ],
                        },
                        level.id || level.label
                      )
                    ),
                  })
                : jsx("p", {
                    className: "mt-2 text-sm",
                    style: { color: "var(--ui-text-secondary)" },
                    children: "No verification levels are declared by this pack.",
                  }),
              jsxs("div", {
                className: "mt-2 rounded border p-2 text-xs",
                style: { borderColor: "var(--ui-stroke-secondary)" },
                children: [
                  jsxs("div", {
                    className: "mb-1 flex items-center justify-between gap-2",
                    children: [
                      jsx("h2", { className: "text-sm font-medium", children: "Registry status" }),
                      jsx("button", {
                        type: "button",
                        className: "rounded border px-2 py-1",
                        style: {
                          borderColor: "var(--ui-stroke-secondary)",
                          color: "var(--ui-text-secondary)",
                        },
                        disabled: loading === true,
                        onClick: onReload,
                        children: loading ? "Reloading…" : "Reload registry",
                      }),
                    ],
                  }),
                  jsxs("div", {
                    className: "flex justify-between gap-2",
                    children: ["Roles", count(counts.roles).toLocaleString()],
                  }),
                  jsxs("div", {
                    className: "flex justify-between gap-2",
                    children: ["Sections", count(counts.sections).toLocaleString()],
                  }),
                  jsxs("div", {
                    className: "flex justify-between gap-2",
                    children: ["Source", "Authenticated pack API"],
                  }),
                  jsxs("div", {
                    className: "flex justify-between gap-2",
                    children: ["Last checked", formatChecked(lastCheckedAt)],
                  }),
                ],
              }),
            ],
          }),
        ],
      }),
    ],
  });
}

function LeadCard({ role }) {
  return jsx("div", {
    className: "flex justify-center",
    children: jsxs("section", {
      className: "w-full max-w-4xl rounded-lg border-2 p-3",
      style: { borderColor: "var(--ui-accent)" },
      "aria-label": "Organisation lead",
      children: [
        jsx("div", {
          className: "text-xs uppercase tracking-wide",
          style: { color: "var(--ui-text-secondary)" },
          children: "Lead",
        }),
        jsx(RoleCard, { role, lead: true }),
      ],
    }),
  });
}

function ConnectorBlock({ sections }) {
  const projected = list(sections);
  if (!projected.length) return null;
  return jsxs("div", {
    className: "flex flex-col items-center",
    "aria-hidden": true,
    children: [
      jsx("div", {
        className: "h-4 border-l",
        style: { borderColor: "var(--ui-accent)" },
      }),
      jsx("div", {
        className: "w-4/5 border-t",
        style: { borderColor: "var(--ui-accent)" },
      }),
      jsx("div", {
        className: "grid w-full gap-2 sm:grid-cols-2 lg:grid-cols-3",
        children: projected.map((section) =>
          jsxs(
            "div",
            {
              className: "flex flex-col items-center",
              children: [
                jsx("div", {
                  className: "h-3 border-l",
                  style: { borderColor: "var(--ui-accent)" },
                }),
                jsx(Badge, {
                  children: display(section.lane, display(section.label, "Section")),
                }),
              ],
            },
            section.id || section.label
          )
        ),
      }),
    ],
  });
}

function OrganisationSection({ section = {}, open = true, onToggle, leadLabel }) {
  const roles = list(section.roles);
  const sectionId = display(section.id, display(section.label, "section"));
  return jsxs("section", {
    className: "overflow-hidden rounded-lg border",
    style: { borderColor: "var(--ui-stroke-secondary)" },
    children: [
      jsxs("button", {
        type: "button",
        className:
          "flex w-full flex-col items-start justify-between gap-2 p-3 text-left sm:flex-row",
        "aria-expanded": open,
        "aria-controls": `developer-org-section-${sectionId}`,
        "data-section-id": sectionId,
        onClick: () => onToggle(sectionId),
        children: [
          jsxs("span", {
            children: [
              jsx("span", {
                className: "block font-medium",
                children: display(section.label, "Section"),
              }),
              section.description
                ? jsx("span", {
                    className: "mt-1 block text-sm",
                    style: { color: "var(--ui-text-secondary)" },
                    children: section.description,
                  })
                : null,
            ],
          }),
          jsxs("span", {
            className: "flex flex-wrap gap-1",
            children: [
              section.lane ? jsx(Badge, { children: section.lane }) : null,
              jsx(Badge, {
                children: `${roles.length.toLocaleString()} ${
                  roles.length === 1 ? "role" : "roles"
                }`,
              }),
              jsx(Badge, { children: open ? "Collapse ↑" : "Expand ↓" }),
            ],
          }),
        ],
      }),
      open
        ? jsxs("div", {
            id: `developer-org-section-${sectionId}`,
            className: "border-t p-3",
            style: { borderColor: "var(--ui-stroke-secondary)" },
            children: [
              jsx("div", {
                className: "mb-2 text-xs uppercase tracking-wide",
                style: { color: "var(--ui-text-secondary)" },
                children: `Reports upward into ${display(leadLabel, "Lead")}`,
              }),
              roles.length
                ? jsx("div", {
                    className: "grid gap-2 lg:grid-cols-2",
                    children: roles.map((role) =>
                      jsx(RoleCard, { role }, role.id || role.label)
                    ),
                  })
                : jsx("p", {
                    style: { color: "var(--ui-text-secondary)" },
                    children: "No roles are declared in this section.",
                  }),
            ],
          })
        : null,
    ],
  });
}

function AliasPanel({ organization, labels }) {
  const aliases = list(organization.role_aliases);
  const proposals = list(organization.proposed_capabilities);
  return jsxs("section", {
    className: "rounded-lg border p-3",
    style: { borderColor: "var(--ui-stroke-secondary)" },
    children: [
      jsx("h2", {
        className: "font-medium",
        children: "Approved role aliases & proposed capability additions",
      }),
      jsx("p", {
        className: "mt-1 text-sm",
        style: { color: "var(--ui-text-secondary)" },
        children:
          "Pack-declared aliases and proposed additions remain visible without changing runtime policy.",
      }),
      jsx("div", {
        className: "mt-2 grid gap-2",
        children: [
          ...aliases.map((group) =>
            jsxs(
              "article",
              {
                className: "flex flex-wrap gap-2 rounded border p-2 text-sm",
                style: { borderColor: "var(--ui-stroke-secondary)" },
                children: [
                  jsx("strong", { children: labels[group.role_id] || "Mapped role" }),
                  jsx("span", { style: { color: "var(--ui-accent)" }, children: "→" }),
                  jsx("span", {
                    style: { color: "var(--ui-text-secondary)" },
                    children: list(group.aliases).join(", "),
                  }),
                ],
              },
              group.role_id
            )
          ),
          ...proposals.map((proposal, index) =>
            jsxs(
              "article",
              {
                className: "rounded border p-2 text-sm",
                style: { borderColor: "var(--ui-stroke-secondary)" },
                children: [
                  jsx("strong", {
                    className: "block",
                    children: display(proposal.name, "Proposed capability"),
                  }),
                  jsx("span", {
                    className: "mt-1 block",
                    style: { color: "var(--ui-text-secondary)" },
                    children: display(proposal.detail, ""),
                  }),
                ],
              },
              `proposal-${index}`
            )
          ),
          !aliases.length && !proposals.length
            ? jsx("p", {
                style: { color: "var(--ui-text-secondary)" },
                children: "No aliases or proposed capabilities are declared by this pack.",
              })
            : null,
        ],
      }),
    ],
  });
}

function InvokeMatrixPanel({ organization, labels }) {
  const rows = list(organization.invoke_matrix);
  return jsxs("section", {
    className: "rounded-lg border p-3",
    style: { borderColor: "var(--ui-stroke-secondary)" },
    children: [
      jsx("h2", { className: "font-medium", children: "Invoke matrix" }),
      jsx("p", {
        className: "mt-1 text-sm",
        style: { color: "var(--ui-text-secondary)" },
        children: "Pack-defined routing guidance for primary and supporting roles.",
      }),
      rows.length
        ? jsx("div", {
            className: "mt-2 grid gap-2 lg:grid-cols-2",
            children: rows.map((row, index) => {
              const supporting = list(row.supporting_role_ids).map(
                (roleId) => labels[roleId] || "Mapped role"
              );
              return jsxs(
                "article",
                {
                  className:
                    "grid grid-cols-2 gap-x-3 gap-y-1 rounded border p-2 text-sm",
                  style: { borderColor: "var(--ui-stroke-secondary)" },
                  children: [
                    jsx("strong", {
                      className: "col-span-2",
                      children: display(row.trigger, ""),
                    }),
                    jsx("span", {
                      style: { color: "var(--ui-text-secondary)" },
                      children: "Primary",
                    }),
                    jsx("span", {
                      children: labels[row.primary_role_id] || "Mapped role",
                    }),
                    jsx("span", {
                      style: { color: "var(--ui-text-secondary)" },
                      children: "Supporting",
                    }),
                    jsx("span", {
                      children: supporting.length ? supporting.join(", ") : "None declared",
                    }),
                    jsx("span", {
                      style: { color: "var(--ui-text-secondary)" },
                      children: "Verification",
                    }),
                    jsx("span", { children: display(row.verification, "") }),
                  ],
                },
                `invoke-${index}`
              );
            }),
          })
        : jsx("p", {
            className: "mt-2",
            style: { color: "var(--ui-text-secondary)" },
            children: "No invoke guidance is declared by this pack.",
          }),
    ],
  });
}

function TelemetryPanel({ data }) {
  const pack = data.pack;
  const delegates = data.telemetry.delegates || {};
  const standalone = data.telemetry.standalone_runs || {};
  const quota = data.telemetry.codex_quota || {};
  const delegateState = evidenceState(delegates);
  const standaloneState = evidenceState(standalone);
  const quotaState = evidenceState(quota);
  const models = quotaState === "unavailable" ? [] : list(quota.models);

  return jsxs("section", {
          className: "rounded border p-3",
          style: { borderColor: "var(--ui-stroke-secondary)" },
          children: [
            jsx("h2", { className: "font-medium", children: "Aggregate telemetry" }),
            jsxs("div", {
              className: "mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-4",
              children: [
                jsx(Metric, {
                  label: "Delegate calls",
                  value: delegates.delegate_calls,
                  detail: `${count(delegates.child_sessions)} child sessions`,
                  state: delegateState,
                }),
                jsx(Metric, {
                  label: "Active delegated",
                  value: delegates.active_child_sessions,
                  detail: `${count(delegates.unmapped_child_sessions)} unmapped`,
                  state: delegateState,
                }),
                jsx(Metric, {
                  label: "Standalone succeeded",
                  value: standalone.counts && standalone.counts.succeeded,
                  detail: `${count(standalone.counts && standalone.counts.failed)} failed`,
                  state: standaloneState,
                }),
                jsx(Metric, {
                  label: "Pack assets",
                  value: Object.keys(pack.assets || {}).length,
                  detail: "validated files",
                }),
              ],
            }),
            jsxs("div", {
              className: "mt-3 grid gap-2 sm:grid-cols-2",
              children: [
                jsxs("div", {
                  className: "rounded border p-2",
                  style: { borderColor: "var(--ui-stroke-secondary)" },
                  children: [
                    jsx("h3", { className: "text-sm font-medium", children: "Delegation source" }),
                    jsx(EvidenceStatus, {
                      state: delegateState,
                      windowDays: delegates.window_days,
                    }),
                  ],
                }),
                jsxs("div", {
                  className: "rounded border p-2",
                  style: { borderColor: "var(--ui-stroke-secondary)" },
                  children: [
                    jsx("h3", { className: "text-sm font-medium", children: "Standalone source" }),
                    jsx(EvidenceStatus, { state: standaloneState }),
                  ],
                }),
              ],
            }),
            jsxs("div", {
              className: "mt-3 rounded border p-2",
              style: { borderColor: "var(--ui-stroke-secondary)" },
              children: [
                jsx("h3", {
                  className: "text-sm font-medium",
                  children: "Quota snapshot (requested by default)",
                }),
                jsx(EvidenceStatus, { state: quotaState }),
                quotaState === "unavailable"
                  ? jsx("p", {
                      className: "mt-2 text-xs",
                      style: { color: "var(--ui-text-secondary)" },
                      children: "Quota values are unavailable.",
                    })
                  : models.length
                  ? jsx("div", {
                      className: "mt-2 grid gap-2 sm:grid-cols-2",
                      children: models.map((model) => {
                        const rawRemaining =
                          model && model.primary && model.primary.remaining_percent;
                        const parsedRemaining =
                          rawRemaining === null || rawRemaining === undefined
                            ? null
                            : Number(rawRemaining);
                        const remaining = Number.isFinite(parsedRemaining)
                          ? parsedRemaining
                          : null;
                        return jsxs(
                          "div",
                          {
                            className: "flex justify-between rounded border p-2",
                            style: { borderColor: "var(--ui-stroke-secondary)" },
                            children: [
                              jsx("span", { children: model.model || "Model" }),
                              jsx("strong", {
                                children:
                                  remaining === null
                                    ? "Not measured"
                                    : `${Math.round(remaining)}% remaining`,
                              }),
                            ],
                          },
                          model.model
                        );
                      }),
                    })
                  : jsx("p", {
                      className: "mt-2 text-xs",
                      style: { color: "var(--ui-text-secondary)" },
                      children:
                        quotaState === "partial"
                          ? "No quota models were included in the partial result."
                          : "Measured: 0 quota models.",
                    }),
              ],
            }),
    ],
  });
}

function LoadedOrganisation({
  ctx,
  data,
  openSections = {},
  onToggleSection = () => {},
  onReload = () => {},
  loading = false,
  lastCheckedAt = null,
}) {
  const pack = data.pack;
  const organization = pack.organization || {};
  const lead = pack.organization.lead;
  const sections = pack.organization.sections;
  const links = pack.links;
  const labels = roleIndex(pack);
  return jsx(ScrollArea, {
    className: "h-full",
    children: jsxs("main", {
      className: "flex min-h-full flex-col gap-3 p-4 text-sm",
      children: [
        jsx(OverviewCard, {
          pack,
          onReload,
          loading,
          lastCheckedAt,
        }),
        jsx(TelemetryPanel, { data }),
        jsx(LeadCard, { role: lead }),
        jsx(ConnectorBlock, { sections }),
        jsx("div", {
          className: "grid gap-3",
          children: list(sections).map((section) =>
            jsx(
              OrganisationSection,
              {
                section,
                open: Object.prototype.hasOwnProperty.call(openSections, section.id)
                  ? openSections[section.id]
                  : true,
                onToggle: onToggleSection,
                leadLabel: lead.label,
              },
              section.id || section.label
            )
          ),
        }),
        jsx(AliasPanel, { organization, labels }),
        jsx(InvokeMatrixPanel, { organization, labels }),
        list(links).length
          ? jsx("nav", {
              className: "flex flex-wrap gap-2",
              "aria-label": "Organisation links",
              children: list(links).map((link) =>
                jsx(
                  "button",
                  {
                    type: "button",
                    className: "rounded border px-2 py-1",
                    style: {
                      borderColor: "var(--ui-stroke-secondary)",
                      color: "var(--ui-text-secondary)",
                    },
                    onClick: () => {
                      void ctx.os.openExternal(link.url);
                    },
                    children: link.label,
                  },
                  link.url
                )
              ),
            })
          : null,
      ],
    }),
  });
}

function LoadedOrganisationPage({ ctx, data, onReload, loading, lastCheckedAt }) {
  const [openSections, setOpenSections] = useState({});
  const toggleSection = (sectionId) => {
    setOpenSections((previous) => ({
      ...previous,
      [sectionId]: Object.prototype.hasOwnProperty.call(previous, sectionId)
        ? !previous[sectionId]
        : false,
    }));
  };
  return jsx(LoadedOrganisation, {
    ctx,
    data,
    openSections,
    onToggleSection: toggleSection,
    onReload,
    loading,
    lastCheckedAt,
  });
}

function OrganisationPage({ ctx }) {
  const activeConnection = useValue(host.state.connectionId);
  const activeProfile = useValue(host.state.profile);
  const summary = useQuery({
    queryKey: summaryQueryKey(activeConnection, activeProfile),
    queryFn: () => ctx.rest("/summary"),
    retry: false,
    refetchInterval: 300_000,
  });

  if (summary.isLoading) {
    return jsx("main", {
      className: "p-4 text-sm",
      style: { color: "var(--ui-text-secondary)" },
      children: "Loading configured organisation pack…",
    });
  }
  if (summary.isError || !summary.data) {
    return jsxs("main", {
      className: "flex flex-col gap-3 p-4 text-sm",
      style: { color: "var(--ui-text-secondary)" },
      children: [
        jsx("p", { children: "Organisation data is unavailable." }),
        jsx("p", {
          children:
            "Run the selected-pack verifier and check the plugin configuration, then retry.",
        }),
        jsx("button", {
          type: "button",
          className: "w-fit rounded border px-2 py-1",
          style: {
            borderColor: "var(--ui-stroke-secondary)",
            color: "var(--ui-text-secondary)",
          },
          onClick: () => {
            void summary.refetch();
          },
          children: "Retry",
        }),
      ],
    });
  }
  return jsx(LoadedOrganisationPage, {
    ctx,
    data: summary.data,
    loading: summary.isFetching === true,
    lastCheckedAt: summary.dataUpdatedAt,
    onReload: () => {
      void summary.refetch();
    },
  });
}

export default {
  id: "developer-org-plugin",
  name: "Developer Organisation",
  version: VERSION,
  defaultEnabled: false,
  register(ctx) {
    ctx.registerMany([
      {
        id: "page",
        area: ROUTES_AREA,
        data: { path: "/developer-organisation" },
        render: () => jsx(OrganisationPage, { ctx }),
      },
      {
        id: "nav",
        area: SIDEBAR_NAV_AREA,
        data: {
          path: "/developer-organisation",
          label: "Developer Organisation",
          codicon: "organization",
        },
      },
    ]);
  },
};
