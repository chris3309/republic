import { Dashboard } from "@/components/Dashboard";

/** One town, live: `/town/<simulation id>`. */
export default async function TownPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <Dashboard simId={decodeURIComponent(id)} />;
}
