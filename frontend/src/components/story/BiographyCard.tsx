"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, api } from "@/lib/api";
import type { StorySummary } from "@/lib/types";

/** The life in one paragraph, written on demand from the timeline. */
export function BiographyCard({
  simId,
  citizenId,
  summary,
  onWritten,
}: {
  simId: string;
  citizenId: string;
  summary: StorySummary | null;
  onWritten: () => void;
}) {
  const [writing, setWriting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const write = async () => {
    setWriting(true);
    setProblem(null);
    try {
      await api.writeBiography(simId, citizenId);
      onWritten();
    } catch (e) {
      setProblem((e instanceof ApiError && e.reason) || "the server did not answer");
    }
    setWriting(false);
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>In short</CardTitle>
        <Button disabled={writing || summary?.up_to_date} onClick={() => void write()}>
          {writing ? "Writing…" : summary ? "Write it again" : "Write a biography"}
        </Button>
      </CardHeader>
      <CardContent>
        {summary ? (
          <>
            <p className="text-sm leading-relaxed text-stone-200">{summary.text}</p>
            <p className="mt-2 text-[10px] text-stone-500">
              {summary.written_by === "mock"
                ? "Put together from the timeline without a model"
                : `Written from the timeline by ${summary.written_by}, which can get things wrong`}
              , on day {summary.day}.{!summary.up_to_date && " More has happened since."}
            </p>
          </>
        ) : (
          <p className="text-[11px] text-stone-500">
            Nobody has written about them yet. A biography is made from the timeline below, and the town never gets to
            read it.
          </p>
        )}
        {problem && (
          <p role="alert" className="mt-2 text-[11px] text-amber-200">
            It was not written: {problem}.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
