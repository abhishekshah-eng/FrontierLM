import { createBrowserRouter, Navigate } from "react-router-dom";

import { AppLayout } from "@/components/layout/AppLayout";
import { EmptyState } from "@/components/ui/States";
import { BenchmarkDetailPage } from "@/features/benchmarks/BenchmarkDetailPage";
import { BenchmarksPage } from "@/features/benchmarks/BenchmarksPage";
import { ComparePage } from "@/features/compare/ComparePage";
import { ConfigsPage } from "@/features/configs/ConfigsPage";
import { PromptEditorPage } from "@/features/prompts/PromptEditorPage";
import { PromptsPage } from "@/features/prompts/PromptsPage";
import { DatasetDetailPage } from "@/features/datasets/DatasetDetailPage";
import { DatasetsPage } from "@/features/datasets/DatasetsPage";
import { ExperimentDetailPage } from "@/features/experiments/ExperimentDetailPage";
import { ExperimentsPage } from "@/features/experiments/ExperimentsPage";
import { NewExperimentPage } from "@/features/experiments/NewExperimentPage";
import { ImportPage } from "@/features/imports/ImportPage";
import { NewImportPage } from "@/features/imports/NewImportPage";
import { LeaderboardPage } from "@/features/leaderboard/LeaderboardPage";
import { MethodologyPage } from "@/features/methodology/MethodologyPage";
import { ModelDetailPage } from "@/features/models/ModelDetailPage";
import { AddModelPage } from "@/features/models/AddModelPage";
import { ModelsPage } from "@/features/models/ModelsPage";
import { RunPage } from "@/features/runs/RunPage";

export const router = createBrowserRouter([
  {
    element: <AppLayout />,
    children: [
      { path: "/", element: <LeaderboardPage /> },
      { path: "/benchmarks", element: <BenchmarksPage /> },
      { path: "/benchmarks/:slug", element: <BenchmarkDetailPage /> },
      { path: "/models", element: <ModelsPage /> },
      { path: "/models/new", element: <AddModelPage /> },
      { path: "/models/:slug", element: <ModelDetailPage /> },
      { path: "/compare", element: <ComparePage /> },
      { path: "/configs", element: <ConfigsPage /> },
      { path: "/prompts", element: <PromptsPage /> },
      { path: "/prompts/new", element: <PromptEditorPage key="new" /> },
      { path: "/prompts/:slug", element: <PromptEditorPage key="edit" /> },
      { path: "/experiments", element: <ExperimentsPage /> },
      { path: "/experiments/new", element: <NewExperimentPage /> },
      { path: "/experiments/:id", element: <ExperimentDetailPage /> },
      { path: "/runs/:id", element: <RunPage /> },
      { path: "/datasets", element: <DatasetsPage /> },
      { path: "/datasets/import", element: <NewImportPage /> },
      { path: "/datasets/:slug", element: <DatasetDetailPage /> },
      { path: "/imports", element: <Navigate to="/datasets?tab=imports" replace /> },
      { path: "/imports/:id", element: <ImportPage /> },
      { path: "/methodology", element: <MethodologyPage /> },
      { path: "*", element: <EmptyState title="Page not found" description="This page does not exist." /> },
    ],
  },
]);
