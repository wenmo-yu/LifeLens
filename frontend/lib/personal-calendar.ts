"use client";

import { readPersonalCalendar, type PersonalCalendar } from "@/lib/api";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { useEffect, useState } from "react";

export function usePersonalCalendar(day?: string) {
  const revision = usePersonalSessionRevision();
  const key = `${revision}:${day ?? ""}`;
  const [result, setResult] = useState<{ key: string; data?: PersonalCalendar; error?: string }>();

  useEffect(() => {
    const controller = new AbortController();
    void readPersonalCalendar(day, controller.signal).then((data) => {
      if (!controller.signal.aborted) setResult({ key, data });
    }, (failure) => {
      if (!controller.signal.aborted) {
        setResult({ key, error: failure instanceof Error ? failure.message : "周历读取失败。" });
      }
    });
    return () => controller.abort();
  }, [day, key]);

  return result?.key === key ? result : undefined;
}

export function shiftCalendarDay(day: string, offset: number) {
  const date = new Date(`${day}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}

export function todayInZone(timeZone: string) {
  const format = new Intl.DateTimeFormat("sv-SE", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
  });
  return format.format(new Date());
}
