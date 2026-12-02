import type { Metadata } from "next";
import { TimelineWorkspace } from "./timeline-workspace";

export const metadata: Metadata = { title: "人生时间线 · LifeLens" };

export default function TimelinePage() {
  return <TimelineWorkspace />;
}
