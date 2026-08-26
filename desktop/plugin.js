import {
  host,
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  ScrollArea,
  useQuery,
  useValue,
} from "@hermes/plugin-sdk";
import { jsx, jsxs } from "react/jsx-runtime";

const VERSION = "0.1.0";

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

function RoleCard({ role }) {
  return jsxs("article", {
    className: "rounded border p-3",
    style: { borderColor: "var(--ui-stroke-secondary)" },
    children: [
      jsx("h4", { className: "font-medium", children: role.label || "Unnamed role" }),
      jsx("div", {
        className: "mt-0.5 text-xs uppercase tracking-wide",
        style: { color: "var(--ui-text-secondary)" },
        children: role.title || "Role",
      }),
      jsx("p", {
        className: "mt-2 text-sm leading-relaxed",
        style: { color: "var(--ui-text-secondary)" },
        children: role.summary || "",
      }),
    ],
  });
}

function Section({ section }) {
  return jsxs("section", {
    className: "rounded border p-3",
    style: { borderColor: "var(--ui-stroke-secondary)" },
    children: [
      jsx("h3", { className: "text-sm font-medium", children: section.label || "Section" }),
      jsx("div", {
        className: "mt-2 grid gap-2 sm:grid-cols-2",
        children: list(section.roles).map((role) =>
          jsx(RoleCard, { role }, role.id || role.label)
        ),
      }),
    ],
  });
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

function LoadedOrganisation({ ctx, data }) {
  const pack = data.pack;
  const lead = pack.organization.lead;
  const sections = pack.organization.sections;
  const links = pack.links;
  const delegates = data.telemetry.delegates || {};
  const standalone = data.telemetry.standalone_runs || {};
  const quota = data.telemetry.codex_quota || {};
  const delegateState = evidenceState(delegates);
  const standaloneState = evidenceState(standalone);
  const quotaState = evidenceState(quota);
  const models = quotaState === "unavailable" ? [] : list(quota.models);

  return jsx(ScrollArea, {
    className: "h-full",
    children: jsxs("main", {
      className: "flex min-h-full flex-col gap-3 p-4 text-sm",
      children: [
        jsxs("header", {
          className: "rounded border p-3",
          style: { borderColor: "var(--ui-stroke-secondary)" },
          children: [
            jsx("div", {
              className: "text-xs uppercase tracking-wide",
              style: { color: "var(--ui-text-secondary)" },
              children: "Configured organisation pack",
            }),
            jsx("h1", { className: "mt-1 text-base font-medium", children: pack.label }),
          ],
        }),
        jsxs("section", {
          className: "rounded border p-3",
          style: { borderColor: "var(--ui-stroke-secondary)" },
          children: [
            jsx("div", {
              className: "text-xs uppercase tracking-wide",
              style: { color: "var(--ui-text-secondary)" },
              children: "Lead",
            }),
            jsx("h2", { className: "mt-1 font-medium", children: lead.label }),
            jsx("div", {
              className: "mt-0.5 text-xs",
              style: { color: "var(--ui-text-secondary)" },
              children: lead.title,
            }),
            jsx("p", {
              className: "mt-2 leading-relaxed",
              style: { color: "var(--ui-text-secondary)" },
              children: lead.summary,
            }),
          ],
        }),
        jsxs("section", {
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
        }),
        jsx("div", {
          className: "grid gap-3",
          children: list(sections).map((section) =>
            jsx(Section, { section }, section.id || section.label)
          ),
        }),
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
  return jsx(LoadedOrganisation, { ctx, data: summary.data });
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
