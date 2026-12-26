import {
  HeadContent,
  Outlet,
  Scripts,
  createRootRoute,
  useNavigate,
  useRouterState,
} from "@tanstack/react-router"
import { TanStackRouterDevtoolsPanel } from "@tanstack/react-router-devtools"
import { TanStackDevtools } from "@tanstack/react-devtools"

import appCss from "../styles.css?url"
import {
  MutationCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query"
import {
  ThemeProvider,
  isThemeMode,
  useTheme,
} from "@/components/theme-provider"
import { LinkPrefsProvider } from "@/components/link-prefs-provider"
import { AppSidebar } from "@/components/app-sidebar"
import { SidePanelMenu } from "@/components/side-panel-menu"
import { useIsMobile } from "@/hooks/use-mobile"
import { useMenuLook } from "@/lib/menu-look"
import { useFirstPaintPrefs } from "@/lib/first-paint-prefs"
import { ChatDock } from "@/components/chat/chat-dock-panel"
import { ChatDockProvider } from "@/components/chat/chat-dock"
import {
  ChangeSetGuard,
  ChangeSetLine,
} from "@/components/change-sets/change-set-line"
import { JobOffLine } from "@/components/jobs/job-off-line"
import { closeAllTerminals } from "@/lib/terminal-sessions"
import { Terminals } from "@/components/terminal-sessions"
import { SiteHeader } from "@/components/site-header"
import { SetupWizard } from "@/components/setup/setup-wizard"
import { GettingStartedDialog } from "@/components/setup/checklist"
import { WhatsNew } from "@/components/whats-new/whats-new-dialog"
import { UpdatePrompt } from "@/components/update-prompt"
import { PresenceProvider } from "@/lib/presence-context"
import { ErrorBoundary } from "@/components/error-boundary"
import { IntegrationGate } from "@/components/integration-gate"
import { TenantDeletingGate } from "@/components/tenant-deleting"
import { IncomingDeliveriesCard } from "@/components/delivery-card"
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar"
import { TooltipProvider } from "@/components/ui/tooltip"
import { Toaster } from "@/components/ui/sonner"
import { Loading } from "@/components/loading"
import { Fragment, useEffect, useState } from "react"
import { useMe } from "@/lib/use-me"
import { useLoadStatusLabels } from "@/components/monitoring/status-palette"
import { pageTitle, setTitleSuffix } from "@/lib/page-title"
import { setTenantDeletingHandler, setUnauthorizedHandler } from "@/lib/api"
import { PlanDetailsHost } from "@/components/planning/plan-details"
import { EditConflictHost } from "@/components/edit-conflict-dialog"
import { ProveDialogHost } from "@/components/prove-dialog"
import { setObjectReloader } from "@/lib/edit-conflict"
import { mayRefetch } from "@/lib/edit-hold"
import { isAbout } from "@/lib/save-object"
import { shareStructure } from "@/lib/query-versions"

const queryClient = new QueryClient({
  // Any successful write can produce an audit entry, so invalidate the
  // change-log queries after every mutation. Without this, a detail page's
  // History tab (or the global audit log) keeps serving its cached result for
  // the 30s staleTime window and looks like the change wasn't recorded.
  mutationCache: new MutationCache({
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["changelog"] })
    },
  }),
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      // Keeps the version of a refetched object with what the cache holds.
      structuralSharing: shareStructure,
      // Not the object somebody is typing into (lib/edit-hold.ts).
      refetchOnMount: mayRefetch,
      refetchOnWindowFocus: mayRefetch,
      refetchOnReconnect: mayRefetch,
      // Don't retry on auth/permission failures - they won't fix themselves
      // with another fetch and they make every page sit on "Loading…" for
      // 6+ seconds. Other errors still get the default 3 retries.
      retry: (failureCount, error) => {
        const status = (error as { status?: number } | undefined)?.status
        if (status && [401, 403, 404, 409].includes(status)) return false
        return failureCount < 3
      },
    },
  },
})

// A server-side 401 (session expired) → re-resolve auth; the layout guard
// below then redirects to /login. Registered once, module-side.
setUnauthorizedHandler(() => {
  queryClient.invalidateQueries({ queryKey: ["me"] })
})
// Their tenant is being deleted: `me` says so, and the gate below shows it.
// Every request of a page is refused then; asking once is enough.
setTenantDeletingHandler(() => {
  void queryClient.refetchQueries(
    { queryKey: ["me"] },
    { cancelRefetch: false }
  )
})

// FOUC fix: this script runs SYNCHRONOUSLY in the document <head> before
// any paint. Reads localStorage and writes `class="dark"` on <html>
// before React ever renders, so the saved theme is in effect from the
// first paint. Without this, SSR sends class="" → user sees a light
// flash → React mounts → adds .dark → repaint. With this, the html tag
// already has the right class server-side and client-side.
const THEME_BOOT_SCRIPT = `(function(){try{
  var t = localStorage.getItem("danbyte-theme") || localStorage.getItem("danbyte-theme-default");
  if (t !== "dark" && t !== "light") {
    t = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  if (t === "dark") document.documentElement.classList.add("dark");
  if (localStorage.getItem("danbyte-link-icons") === "on")
    document.documentElement.classList.add("link-icons");
  var lc = localStorage.getItem("danbyte-link-color");
  if (lc) document.documentElement.style.setProperty("--link-color", lc);
}catch(e){}})();`

export const Route = createRootRoute({
  head: () => ({
    meta: [
      { charSet: "utf-8" },
      { name: "viewport", content: "width=device-width, initial-scale=1" },
      { title: "Danbyte" },
    ],
    links: [
      { rel: "stylesheet", href: appCss },
      // Default brand favicon (the blue Danbyte "D"). A custom favicon set in
      // Admin → Identity overrides the <link> href at runtime (see AppLayout).
      { rel: "icon", href: "/favicon.ico", sizes: "any" },
      {
        rel: "icon",
        type: "image/png",
        href: "/favicon-32.png",
        sizes: "32x32",
      },
      { rel: "apple-touch-icon", href: "/apple-touch-icon.png" },
      { rel: "manifest", href: "/manifest.json" },
    ],
    scripts: [
      // No `src` → inline script in <head>; no defer/async → blocking,
      // exactly what we want for a pre-paint theme class.
      { children: THEME_BOOT_SCRIPT },
    ],
  }),
  notFoundComponent: () => (
    <main className="container mx-auto p-4 pt-16">
      <h1 className="text-2xl font-semibold">404</h1>
      <p className="mt-2 text-muted-foreground">
        The requested page could not be found.
      </p>
    </main>
  ),
  shellComponent: RootDocument,
  component: AppLayout,
})

// Routes reachable without a session (see AppLayout).
const PUBLIC_ROUTES = new Set([
  "/login",
  "/set-password",
  "/forgot-password",
  "/reset-password",
  // The identity provider's window after "Sign in again".
  "/confirmed",
  // The button in an on-call mail.
  "/acknowledge",
])

// AppLayout - every page hangs off this. Sidebar + header + outlet.
// The SidebarProvider exposes a context that SidebarTrigger consumes,
// so the toggle button in the header collapses/expands the sidebar.
function AppLayout() {
  // Brand the browser tab from the admin "deployment name" setting (falls back
  // to Danbyte). useMe is cached, so this is a no-op fetch after first load.
  const { me, isLoading } = useMe()
  // One fetch for the tenant's own names for the six check states, warm before
  // any list paints its Monitoring column (see status-palette.ts).
  useLoadStatusLabels(me.is_authenticated)
  const drawable = useFirstPaintPrefs(
    me.is_authenticated ? (me.id ?? null) : null
  )
  // The sheet of a narrow window has room for one column.
  const isMobile = useIsMobile()
  const side = useMenuLook().style === "side" && !isMobile
  const navigate = useNavigate()
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  // Routes reachable without a session - rendered bare, no sidebar, and the
  // auth guard never bounces them to /login. (Public share links were removed;
  // no /share/* exemption remains - every data route requires a session.)
  const isPublic = PUBLIC_ROUTES.has(pathname)

  useEffect(() => {
    // The deployment name is the tab-title SUFFIX; each page prepends what
    // it's showing (#100), so a row of tabs is readable.
    setTitleSuffix(me.deployment_name?.trim() || "Danbyte")
    document.title = pageTitle(null)
  }, [me.deployment_name])

  const { setDefaultMode } = useTheme()
  useEffect(() => {
    if (isThemeMode(me.default_theme)) setDefaultMode(me.default_theme)
  }, [me.default_theme, setDefaultMode])

  // "Reload" on an edit conflict: forget the object, mount the page anew.
  const [epoch, setEpoch] = useState(0)
  useEffect(() => {
    setObjectReloader((id) => {
      queryClient.removeQueries({ predicate: (q) => isAbout(q.queryKey, id) })
      setEpoch((n) => n + 1)
      void queryClient.invalidateQueries()
    })
    return () => setObjectReloader(null)
  }, [])

  // Swap the browser-tab icon to the admin's custom favicon when one is set
  // (Admin → Identity), else restore the shipped Danbyte defaults. Mirrors the
  // deployment-name → tab-title branding above. Only the `rel="icon"` links are
  // managed here; `apple-touch-icon` / `manifest` are left as declared.
  useEffect(() => {
    if (typeof document === "undefined") return
    const head = document.head
    head
      .querySelectorAll<HTMLLinkElement>('link[rel="icon"]')
      .forEach((l) => l.remove())
    const add = (attrs: Record<string, string>) => {
      const link = document.createElement("link")
      link.rel = "icon"
      Object.entries(attrs).forEach(([k, v]) => link.setAttribute(k, v))
      head.appendChild(link)
    }
    if (me.favicon_url) {
      add({ href: me.favicon_url })
    } else {
      add({ href: "/favicon.ico", sizes: "any" })
      add({ href: "/favicon-32.png", type: "image/png", sizes: "32x32" })
    }
  }, [me.favicon_url])

  // Auth guard: once /api/me/ resolves, send anonymous visitors to the login
  // page (remembering where they were headed). Public routes render bare,
  // outside this sidebar chrome.
  useEffect(() => {
    // Signed out, here or elsewhere: what the terminals showed goes too.
    if (!isLoading && !me.is_authenticated) closeAllTerminals()
    if (!isLoading && !me.is_authenticated && !isPublic) {
      navigate({
        to: "/login",
        search: { redirect: pathname },
        replace: true,
      })
    }
  }, [isLoading, me.is_authenticated, isPublic, pathname, navigate])

  // Public routes (sign-in and password pages) render bare (no sidebar chrome).
  if (isPublic) return <Outlet />

  // SECURITY: never render an app page until we *know* the caller is
  // authenticated. While /api/me/ is in flight, or when it comes back
  // anonymous (we're mid-redirect to /login), render only a neutral splash -
  // no sidebar, no route Outlet, no data. This prevents any flash of real
  // content to a signed-out visitor. The API enforces auth independently;
  // this just keeps the UI from ever leaking a page it shouldn't.
  // The splash also stays for preferences that change the first paint, where
  // this browser has not seen them yet.
  if (isLoading || !me.is_authenticated || !drawable) return <AuthSplash />

  return (
    // `h-svh` on SidebarProvider is load-bearing. Default shadcn ships
    // `min-h-svh` (allows growth past viewport) which breaks any nested
    // `min-h-0` + `overflow-auto` chain. By bounding the outer wrapper to
    // the viewport, every nested `flex-1 min-h-0` propagates correctly so
    // both the filter rail and the table area get their own scrollbars.
    <SidebarProvider
      className="h-svh md:bg-sidebar"
      style={
        {
          // The side panel's first column; its second has its own.
          "--sidebar-width": `calc(var(--spacing) * ${side ? 48 : 72})`,
          "--header-height": "calc(var(--spacing) * 12)",
        } as React.CSSProperties
      }
    >
      {side ? (
        <SidePanelMenu variant="inset" />
      ) : (
        <AppSidebar variant="inset" />
      )}
      <PresenceProvider>
        <ChatDockProvider>
          {/* overflow-clip, not -hidden: a hidden box is still a scroll
              container, so focusing (or scrolling to) anything past its edge
              shifted the whole page sideways with no way back. A clip box
              can't be scrolled at all. */}
          <SidebarInset className="min-h-0 min-w-0 overflow-clip">
            <SiteHeader />
            {/* Which change set this tab saves into, if any (#582). */}
            <ChangeSetLine />
            <JobOffLine pathname={pathname} />
            {/* min-w-0 is load-bearing on mobile: without it a wide table/tab
              strip forces this column past the viewport and SidebarInset's
              overflow-clip cuts it off (unreachable). With it, the width is
              capped and the page's own overflow-x-auto containers scroll. */}
            <div className="flex min-h-0 min-w-0 flex-1 flex-col">
              {/* Keyed on the pathname: a crashed view (often a browser
                extension mutating React's DOM on unmount) recovers the moment
                the user navigates, instead of dead-until-refresh. */}
              <ErrorBoundary resetKey={pathname}>
                {/* An integration's pages while it is switched off: an
                    empty state, not the API's 404 (#429). */}
                <TenantDeletingGate pathname={pathname}>
                  <IntegrationGate pathname={pathname}>
                    <ChangeSetGuard>
                      <Fragment key={epoch}>
                        <Outlet />
                      </Fragment>
                    </ChangeSetGuard>
                  </IntegrationGate>
                </TenantDeletingGate>
              </ErrorBoundary>
            </div>
            {/* First-time setup wizard - opens by itself on a fresh install
              or tenant, else on request. Mounted once here so it overlays any
              page; the getting-started list opens the same way. */}
            <SetupWizard me={me} />
            <GettingStartedDialog />
            {/* Release highlights after an update - waits for the shell, the
              setup wizard and any other dialog. */}
            <WhatsNew me={me} />
            {/* Incoming deliveries: one card, until opened or closed. */}
            <IncomingDeliveriesCard />
            {/* Browser terminals stay open from page to page. */}
            <Terminals />
          </SidebarInset>
          {/* Docked beside the app rather than over it, so the page stays
            usable while the assistant is open. */}
          <ChatDock />
        </ChatDockProvider>
      </PresenceProvider>
    </SidebarProvider>
  )
}

// Neutral full-screen splash shown while auth is being resolved or while a
// signed-out visitor is being bounced to /login. Deliberately content-free -
// no nav, no data - so a page is never flashed to someone not signed in.
// The shared loader with its text kept for screen readers: the first paint
// stays the bare spinner, and every in-app loader is this same spinner.
function AuthSplash() {
  return (
    <Loading label={false} className="min-h-svh bg-zinc-50 dark:bg-zinc-950" />
  )
}

// RootDocument wraps the whole page including the ThemeProvider so the
// class toggling on <html> can happen before paint.
function RootDocument({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <HeadContent />
      </head>
      <body>
        <ThemeProvider>
          <LinkPrefsProvider>
            <QueryClientProvider client={queryClient}>
              <TooltipProvider delayDuration={200}>
                {children}
                <Toaster richColors closeButton />
                <PlanDetailsHost />
                <EditConflictHost />
                <ProveDialogHost />
                <UpdatePrompt />
              </TooltipProvider>
            </QueryClientProvider>
          </LinkPrefsProvider>
        </ThemeProvider>
        <TanStackDevtools
          config={{ position: "bottom-right" }}
          plugins={[
            {
              name: "Tanstack Router",
              render: <TanStackRouterDevtoolsPanel />,
            },
          ]}
        />
        <Scripts />
      </body>
    </html>
  )
}
