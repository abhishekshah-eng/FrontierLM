export const NAV = [
  { to: "/", label: "Leaderboard", end: true },
  { to: "/models", label: "Models" },
  { to: "/benchmarks", label: "Benchmarks" },
  { to: "/compare", label: "Compare" },
  { to: "/configs", label: "Configs" },
  { to: "/prompts", label: "Prompts" },
  { to: "/experiments", label: "Experiments" },
];

/** Secondary pages, under "More". */
export const MORE_NAV = [
  { to: "/datasets", label: "Datasets", hint: "Import and browse benchmark data" },
  { to: "/methodology", label: "Methodology", hint: "How scores are produced" },
];

/** Breadcrumb label for the first path segment. */
export const SECTION_LABELS: Record<string, string> = {
  models: "Models",
  benchmarks: "Benchmarks",
  compare: "Compare",
  configs: "Configs",
  prompts: "Prompts",
  experiments: "Experiments",
  datasets: "Datasets",
  methodology: "Methodology",
  runs: "Runs",
  imports: "Imports",
};
