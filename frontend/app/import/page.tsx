import type { Metadata } from "next";
import { ImportWorkspace } from "./import-workspace";

export const metadata: Metadata = { title: "资料导入 · LifeLens" };

export default function ImportPage() {
  return <ImportWorkspace />;
}
