import "./globals.css";
import "./components/sidebar.css";
import "./components/grid.css";
import Operations from "./components/Operations.jsx";
export const metadata = {
  title: "The Best | Operations",
  description: "Team spreadsheet workspace",
};
// Persist authenticated shell and server-issued in-memory work ownership across
// Next navigation. Never remount identity/scope merely because the route changes.
export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>
        <Operations />
        {children}
      </body>
    </html>
  );
}
