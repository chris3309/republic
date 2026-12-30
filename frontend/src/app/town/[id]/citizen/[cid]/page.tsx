import { LifeStoryPage } from "@/components/story/LifeStoryPage";

/** One citizen's life: `/town/<simulation id>/citizen/<citizen id>`. */
export default async function StoryPage({ params }: { params: Promise<{ id: string; cid: string }> }) {
  const { id, cid } = await params;
  const [simId, citizenId] = [decodeURIComponent(id), decodeURIComponent(cid)];
  // The key makes someone else's story start from scratch.
  return <LifeStoryPage key={`${simId}:${citizenId}`} simId={simId} citizenId={citizenId} />;
}
