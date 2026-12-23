export const NAV = [
  { to: "/", label: "Leaderboard", end: true },
  { to: "/models", label: "Models" },
  { to: "/benchmarks", label: "Benchmarks" },
  { to: "/compare", label: "Compare" },
  { to: "/configs", label: "Configs" },
  { to: "/experiments", label: "Experiments" },
  { to: "/datasets", label: "Datasets" },
  { to: "/methodology", label: "Methodology" },
];

/** Breadcrumb label for the first path segment. */
export const SECTION_LABELS: Record<string, string> = {
  models: "Models",
  benchmarks: "Benchmarks",
  compare: "Compare",
  configs: "Configs",
  experiments: "Experiments",
  datasets: "Datasets",
  methodology: "Methodology",
  runs: "Runs",
};
