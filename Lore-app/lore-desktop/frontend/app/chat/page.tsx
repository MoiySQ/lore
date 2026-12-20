"use client";

import { Suspense } from "react";
import { redirect, useSearchParams } from "next/navigation";
import { ChatView } from "@/components/ChatView";
import { COURSE_CREATE_URL } from "@/lib/courseRoutes";

function ChatRoute() {
  if (useSearchParams().get("view") === "create") redirect(COURSE_CREATE_URL);
  return <ChatView/>;
}

export default function ChatPage() {
  return <Suspense fallback={null}><ChatRoute /></Suspense>;
}
