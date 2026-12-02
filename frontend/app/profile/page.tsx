import type { Metadata } from "next";
import { ProfileWorkspace } from "./profile-workspace";

export const metadata: Metadata = { title: "个人档案 · LifeLens" };

export default function ProfilePage() {
  return <ProfileWorkspace />;
}
