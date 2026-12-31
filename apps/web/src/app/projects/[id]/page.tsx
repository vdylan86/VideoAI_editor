"use client";

import React from "react";
import { useParams } from "next/navigation";
import { StoryboardWorkspace } from "@/components/storyboard/StoryboardWorkspace";

export default function ProjectStoryboardPage() {
  const params = useParams<{ id: string }>();
  const rawId = params?.id;
  const projectId = Array.isArray(rawId) ? rawId[0] : rawId;

  if (!projectId) {
    return null;
  }

  return <StoryboardWorkspace projectId={projectId} />;
}
