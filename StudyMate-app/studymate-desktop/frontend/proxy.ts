import { timingSafeEqual } from "node:crypto";
import { NextResponse, type NextRequest } from "next/server";

export function proxy(request: NextRequest) {
  const expected = process.env.STUDYMATE_DESKTOP_TOKEN;
  if (!expected) return NextResponse.next();
  const supplied = Buffer.from(request.headers.get("x-studymate-desktop") ?? "");
  const secret = Buffer.from(expected);
  if (supplied.length !== secret.length || !timingSafeEqual(supplied, secret)) {
    return new NextResponse("请从 StudyMate 桌面应用打开。", {status: 403});
  }
  return NextResponse.next();
}
