"use client";

import * as React from "react";
import { Toaster as Sonner, type ToasterProps } from "sonner";

function Toaster(props: ToasterProps) {
  return (
    <Sonner
      theme="light"
      position="top-right"
      closeButton
      toastOptions={{
        style: {
          background: "var(--surface)",
          border: "1px solid var(--line)",
          color: "var(--ink)",
          borderRadius: "14px",
          boxShadow: "var(--shadow-md)",
        },
      }}
      {...props}
    />
  );
}

export { Toaster };
