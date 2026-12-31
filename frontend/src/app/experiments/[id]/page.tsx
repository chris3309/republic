import { ExperimentPage } from "@/components/experiments/ExperimentPage";

/** One experiment: its progress, then its comparison. */
export default async function Experiment({ params }: { params: Promise<{ id: string }> }) {
  const id = decodeURIComponent((await params).id);
  return <ExperimentPage key={id} id={id} />;
}
