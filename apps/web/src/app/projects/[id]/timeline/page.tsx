"use client";

import React from "react";
import { useParams } from "next/navigation";
import { TimelineWorkspace } from "@/components/timeline/TimelineWorkspace";

export default function ProjectTimelinePage() {
  const params = useParams<{ id: string }>();
  const projectId = Array.isArray(params?.id) ? params.id[0] : params?.id;

  if (!projectId) {
    return null;
  }

  return <TimelineWorkspace projectId={projectId} />;
}
