import { redirect } from "next/navigation";

// No home page: the app opens on Data Management.
export default function Home() {
  redirect("/data-management");
}
