import { redirect } from "next/navigation";
import { COURSE_CREATE_URL } from "@/lib/courseRoutes";

export default function GeneratePage() {
  redirect(COURSE_CREATE_URL);
}
