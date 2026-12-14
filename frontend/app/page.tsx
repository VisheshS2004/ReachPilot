// Root route redirecting directly to the Resume Library page.
import { redirect } from "next/navigation";

export default function HomePage() {
  redirect("/resumes");
}
