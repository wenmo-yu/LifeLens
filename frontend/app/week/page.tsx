import type { Metadata } from "next";
import { WeekWorkspace } from "./week-workspace";

export const metadata: Metadata = { title: "每周计划 · LifeLens" };

export default function WeekPage() {
  return <WeekWorkspace />;
}
