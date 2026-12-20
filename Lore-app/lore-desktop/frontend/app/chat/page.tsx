import { redirect } from "next/navigation";
import { ChatView } from "@/components/ChatView";
import { COURSE_CREATE_URL } from "@/lib/courseRoutes";

export default async function ChatPage({searchParams}: PageProps<"/chat">) {
  if ((await searchParams).view === "create") redirect(COURSE_CREATE_URL);
  return <ChatView/>;
}
