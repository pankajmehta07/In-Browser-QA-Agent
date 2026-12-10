import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  Bell,
  BriefcaseBusiness,
  Building2,
  Check,
  CheckCircle2,
  ChevronDown,
  ClipboardList,
  CircleDollarSign,
  FolderKanban,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Pencil,
  Plus,
  Search,
  Settings,
  Sparkles,
  Sun,
  Trash2,
  UserRound,
  Users,
  X,
} from "lucide-react";
import "./style.css";
import "./workspace-theme.css";

const initialUsers = [
  {
    name: "Alice Johnson",
    email: "alice@example.com",
    role: "Admin",
    status: "Active",
  },
  {
    name: "Ramesh Thapa",
    email: "ramesh@example.com",
    role: "Developer",
    status: "Active",
  },
  {
    name: "Maya Chen",
    email: "maya@example.com",
    role: "QA Engineer",
    status: "Active",
  },
  {
    name: "Jordan Lee",
    email: "jordan@example.com",
    role: "Designer",
    status: "Active",
  },
];

const initialProjects = [
  {
    id: "project-qa",
    name: "QA Agent MVP",
    owner: "Neev Badu",
    progress: 0,
    status: "Not Started",
    updated: "Today",
  },
  {
    id: "project-a11y",
    name: "Accessibility Review",
    owner: "Maya Chen",
    progress: 46,
    status: "In progress",
    updated: "Yesterday",
  },
  {
    id: "project-checkout",
    name: "Checkout Redesign",
    owner: "Jordan Lee",
    progress: 100,
    status: "Complete",
    updated: "Aug 28",
  },
];

const initialTasks = [
  {
    id: "task-1",
    name: "Review selector recovery",
    projectId: "project-qa",
    assignee: "Neev Badu",
    priority: "High",
    status: "In progress",
    dueDate: "",
  },
  {
    id: "task-2",
    name: "Audit dashboard contrast",
    projectId: "project-a11y",
    assignee: "Maya Chen",
    priority: "Medium",
    status: "To do",
    dueDate: "",
  },
  {
    id: "task-3",
    name: "Validate checkout flow",
    projectId: "project-checkout",
    assignee: "Jordan Lee",
    priority: "High",
    status: "Done",
    dueDate: "",
  },
];

const initialProfile = {
  name: "Neev Badu",
  email: "user@example.com",
  title: "QA Lead",
};
const initialSettings = {
  compactView: false,
  showCompletedTasks: true,
  confirmDeletes: true,
  homePage: "dashboard",
  taskSort: "added",
};
const demoAdminEmail = "user@example.com";
const domVariants = [
  { value: "original", label: "Original DOM" },
  { value: "changed", label: "Changed DOM" },
  { value: "flaky", label: "Flaky DOM" },
];
const navigation = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "projects", label: "Projects", icon: FolderKanban },
  { id: "tasks", label: "Tasks", icon: ClipboardList },
  { id: "users", label: "Users", icon: Users },
  { id: "playground", label: "QA Playground", icon: Sparkles },
  { id: "billing", label: "Billing", icon: CircleDollarSign },
];

function useStoredState(key, initialValue) {
  const [value, setValue] = useState(() => {
    try {
      const stored = window.localStorage.getItem(key);
      return stored ? JSON.parse(stored) : initialValue;
    } catch {
      return initialValue;
    }
  });
  useEffect(() => {
    window.localStorage.setItem(key, JSON.stringify(value));
  }, [key, value]);
  return [value, setValue];
}

function getInitialVariant() {
  const variant = new URLSearchParams(window.location.search).get("variant");
  return ["original", "changed", "flaky"].includes(variant)
    ? variant
    : "original";
}

function App() {
  const [page, setPage] = useState(() => window.localStorage.getItem("acme-signed-in-email") ? "dashboard" : "login");
  const [theme, setTheme] = useState(() =>
    window.localStorage.getItem("browserqa-theme") === "light"
      ? "light"
      : "dark",
  );
  const [variant, setVariant] = useState(getInitialVariant);
  const [flakyButtonName] = useState(() =>
    Math.random() > 0.5 ? "Login" : "Delete",
  );
  const [email, setEmail] = useState("user@example.com");
  const [signedInEmail, setSignedInEmail] = useState(() => window.localStorage.getItem("acme-signed-in-email") || "");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [search, setSearch] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [showNotifications, setShowNotifications] = useState(false);
  const notificationRef = useRef(null);
  const [showVariantMenu, setShowVariantMenu] = useState(false);
  const variantControlRef = useRef(null);
  const variantTriggerRef = useRef(null);
  const variantMenuRef = useRef(null);
  const [users, setUsers] = useStoredState("acme-users", initialUsers);
  const [projects, setProjects] = useStoredState(
    "acme-projects",
    initialProjects,
  );
  const [tasks, setTasks] = useStoredState("acme-tasks", initialTasks);
  const [activity, setActivity] = useStoredState("acme-activity", []);
  const [profile, setProfile] = useStoredState("acme-profile", initialProfile);
  const [settings, setSettings] = useStoredState(
    "acme-settings",
    initialSettings,
  );
  const [plan, setPlan] = useStoredState("acme-plan", "Pro");
  const [projectEditor, setProjectEditor] = useState(undefined);
  const [taskProjectFilter, setTaskProjectFilter] = useState("all");
  const [playground, setPlayground] = useState({
    name: "Smoke test",
    notes: "",
    priority: "Medium",
    requiresApproval: false,
    counter: 0,
    hoverDetected: false,
  });
  const signedInMember = users.find(
    (user) => user.email.toLowerCase() === signedInEmail,
  );
  const isAdmin =
    signedInEmail === demoAdminEmail || signedInMember?.role === "Admin";
  const adminNames = [
    profile.name,
    ...users.filter((user) => user.role === "Admin").map((user) => user.name),
  ];

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    window.localStorage.setItem("browserqa-theme", theme);
  }, [theme]);

  useEffect(() => {
    if (!showNotifications) return;

    function closeOnOutsideClick(event) {
      if (!notificationRef.current?.contains(event.target)) {
        setShowNotifications(false);
      }
    }

    function closeOnEscape(event) {
      if (event.key === "Escape") setShowNotifications(false);
    }

    document.addEventListener("pointerdown", closeOnOutsideClick);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutsideClick);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [showNotifications]);

  useEffect(() => {
    if (!showVariantMenu) return;
    variantMenuRef.current?.querySelector('[aria-selected="true"]')?.focus();

    function closeOnOutsideClick(event) {
      if (!variantControlRef.current?.contains(event.target)) {
        setShowVariantMenu(false);
      }
    }

    function closeOnEscape(event) {
      if (event.key !== "Escape") return;
      setShowVariantMenu(false);
      variantTriggerRef.current?.focus();
    }

    document.addEventListener("pointerdown", closeOnOutsideClick);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutsideClick);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [showVariantMenu]);

  const searchResults = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return [];
    return [
      ...projects.map((item) => ({
        label: item.name,
        kind: "Project",
        page: "projects",
      })),
      ...tasks.map((item) => ({
        label: item.name,
        kind: "Task",
        page: "tasks",
      })),
      ...users.map((item) => ({
        label: item.name,
        kind: "Member",
        page: "users",
      })),
    ]
      .filter((item) => item.label.toLowerCase().includes(query))
      .slice(0, 6);
  }, [projects, tasks, users, search]);

  function showNotice(message) {
    setNotice(message);
    window.setTimeout(() => setNotice(""), 3000);
  }

  function recordActivity(title, context) {
    setActivity((current) =>
      [
        {
          id: crypto.randomUUID(),
          title,
          context,
          at: new Date().toISOString(),
          read: false,
        },
        ...current,
      ].slice(0, 30),
    );
  }

  function navigate(nextPage, keepSearch = false) {
    if (!isAdmin && ["settings", "profile"].includes(nextPage)) return;
    setPage(nextPage);
    setMobileNavOpen(false);
    setSearchOpen(false);
    setShowNotifications(false);
    setShowVariantMenu(false);
    if (!keepSearch) setSearch("");
  }

  function handleLogin(event) {
    event.preventDefault();
    if (password !== "password123" || !email.trim()) {
      setLoginError("Use the demo password password123 to sign in.");
      return;
    }
    const nextEmail = email.trim().toLowerCase();
    if (
      nextEmail !== demoAdminEmail &&
      !users.some((user) => user.email.toLowerCase() === nextEmail)
    ) {
      setLoginError("Enter the email of an existing workspace member.");
      return;
    }
    setLoginError("");
    window.localStorage.setItem("acme-signed-in-email", nextEmail);
    setSignedInEmail(nextEmail);
    navigate(settings.homePage || "dashboard");
  }

  function saveProject(draft) {
    if (!isAdmin) return;
    const existing = projects.find((item) => item.id === draft.id);
    const project = {
      ...draft,
      id: draft.id || crypto.randomUUID(),
      name: draft.name.trim(),
      progress:
        draft.status === "Not Started"
          ? 0
          : draft.status === "Complete"
            ? 100
            : Number(draft.progress),
      updated: "Today",
    };
    setProjects((current) =>
      existing
        ? current.map((item) => (item.id === project.id ? project : item))
        : [...current, project],
    );
    recordActivity(
      `${existing ? "Updated" : "Created"} project ${project.name}`,
      "Projects",
    );
    showNotice(`Project ${existing ? "updated" : "created"}.`);
    setProjectEditor(undefined);
  }

  function deleteProject(project) {
    if (!isAdmin) return;
    if (
      settings.confirmDeletes &&
      !window.confirm(`Delete ${project.name} and its tasks?`)
    )
      return;
    setProjects((current) => current.filter((item) => item.id !== project.id));
    setTasks((current) =>
      current.filter((item) => item.projectId !== project.id),
    );
    setTaskProjectFilter((current) =>
      current === project.id ? "all" : current,
    );
    recordActivity(`Deleted project ${project.name}`, "Projects");
    showNotice("Project deleted.");
  }

  function saveUser(draft, originalEmail) {
    if (!isAdmin) return false;
    const nextEmail = draft.email.trim().toLowerCase();
    if (
      users.some(
        (item) => item.email === nextEmail && item.email !== originalEmail,
      )
    ) {
      showNotice("That email already belongs to a team member.");
      return false;
    }
    const user = { ...draft, name: draft.name.trim(), email: nextEmail };
    setUsers((current) =>
      originalEmail
        ? current.map((item) => (item.email === originalEmail ? user : item))
        : [...current, user],
    );
    const previousName = users.find(
      (item) => item.email === originalEmail,
    )?.name;
    if (previousName && previousName !== user.name) {
      setProjects((current) =>
        current.map((item) =>
          item.owner === previousName ? { ...item, owner: user.name } : item,
        ),
      );
      setTasks((current) =>
        current.map((item) =>
          item.assignee === previousName
            ? { ...item, assignee: user.name }
            : item,
        ),
      );
    }
    recordActivity(
      `${originalEmail ? "Updated" : "Invited"} ${user.name}`,
      "Team",
    );
    showNotice(
      originalEmail
        ? "Member updated."
        : "Member added to this local workspace.",
    );
    return true;
  }

  function deleteUser(user) {
    if (!isAdmin) return;
    if (
      settings.confirmDeletes &&
      !window.confirm(`Remove ${user.name} from the workspace?`)
    )
      return;
    setUsers((current) => current.filter((item) => item.email !== user.email));
    setProjects((current) =>
      current.map((item) =>
        item.owner === user.name ? { ...item, owner: profile.name } : item,
      ),
    );
    setTasks((current) =>
      current.map((item) =>
        item.assignee === user.name ? { ...item, assignee: "" } : item,
      ),
    );
    recordActivity(`Removed ${user.name}`, "Team");
    showNotice("Member removed.");
  }

  function saveTask(draft) {
    const existing = tasks.find((item) => item.id === draft.id);
    if (
      !isAdmin &&
      adminNames.includes(draft.assignee) &&
      existing?.assignee !== draft.assignee
    ) {
      showNotice("Tasks cannot be assigned to an Admin.");
      return false;
    }
    const task = {
      ...draft,
      id: draft.id || crypto.randomUUID(),
      name: draft.name.trim(),
    };
    setTasks((current) =>
      existing
        ? current.map((item) => (item.id === task.id ? task : item))
        : [...current, task],
    );
    recordActivity(
      `${existing ? "Updated" : "Created"} task ${task.name}`,
      "Tasks",
    );
    showNotice(`Task ${existing ? "updated" : "created"}.`);
    return true;
  }

  function toggleTask(task) {
    const status = task.status === "Done" ? "To do" : "Done";
    setTasks((current) =>
      current.map((item) => (item.id === task.id ? { ...item, status } : item)),
    );
    recordActivity(
      `${status === "Done" ? "Completed" : "Reopened"} task ${task.name}`,
      "Tasks",
    );
  }

  function deleteTask(task) {
    if (!isAdmin) return;
    if (settings.confirmDeletes && !window.confirm(`Delete task ${task.name}?`))
      return;
    setTasks((current) => current.filter((item) => item.id !== task.id));
    recordActivity(`Deleted task ${task.name}`, "Tasks");
    showNotice("Task deleted.");
  }

  const themeToggle = (
    <button
      id="theme-toggle"
      className="theme-toggle icon-button"
      type="button"
      aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
      title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
      aria-pressed={theme === "dark"}
      onClick={() =>
        setTheme((current) => (current === "dark" ? "light" : "dark"))
      }
    >
      {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
    </button>
  );
  const variantLabel = (original, changed) =>
    variant === "changed" ? changed : original;
  const navItems =
    variant === "changed"
      ? [
          navigation[0],
          navigation[3],
          navigation[1],
          navigation[4],
          navigation[2],
          navigation[5],
        ]
      : navigation;
  const loginButton =
    variant === "changed" ? (
      <button id="sign-in-button" type="submit">
        Sign In
      </button>
    ) : variant === "flaky" ? (
      <button
        id={flakyButtonName === "Login" ? "login-button" : "delete-button"}
        type={flakyButtonName === "Login" ? "submit" : "button"}
      >
        {flakyButtonName}
      </button>
    ) : (
      <button id="login-button" type="submit">
        Login
      </button>
    );

  if (page === "login") {
    return (
      <main className="login-page min-h-screen text-ink">
        <section className="login-story" aria-label="Product introduction">
          <Brand light />
          <div className="story-content">
            <p className="story-kicker">Acme workspace</p>
            <h1>Acme Projects</h1>
            <p>Keep delivery, tasks, and people moving together.</p>
          </div>
          <p className="story-footnote">Local project management demo</p>
        </section>
        <section className="login-workspace">
          <div className="login-toolbar">
            {themeToggle}
            <span className={`variant-dot ${variant}`} />
            <button
              id="dom-variant-toggle"
              className="variant-button"
              type="button"
              onClick={() =>
                setVariant((current) =>
                  current === "original"
                    ? "changed"
                    : current === "changed"
                      ? "flaky"
                      : "original",
                )
              }
            >
              DOM Variant: {variant}
            </button>
          </div>
          <div className="login-card">
            <div className="mobile-brand">
              <Brand />
            </div>
            <p className="eyebrow">Welcome back</p>
            <h2>Login</h2>
            <p className="subtle">Sign in to your local demo workspace.</p>
            <form onSubmit={handleLogin}>
              <label htmlFor={variant === "changed" ? "work-email" : "email"}>
                {variantLabel("Email", "Work Email")}
              </label>
              <input
                id={variant === "changed" ? "work-email" : "email"}
                aria-label={variantLabel("Email", "Work Email")}
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
              <div className="label-row">
                <label htmlFor="password">Password</label>
                <button
                  className="text-button"
                  type="button"
                  onClick={() =>
                    showNotice(
                      "This demo does not send email. Use password123 to sign in.",
                    )
                  }
                >
                  Forgot password?
                </button>
              </div>
              <div className="password-field">
                <input
                  id="password"
                  aria-label="Password"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="Enter password123"
                  required
                />
                <button
                  type="button"
                  className="show-password"
                  onClick={() => setShowPassword((current) => !current)}
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
              {loginError && (
                <p className="form-error" role="alert">
                  {loginError}
                </p>
              )}
              <div
                className={`button-row ${variant === "changed" ? "moved" : ""}`}
              >
                {loginButton}
              </div>
            </form>
            <p className="login-hint">
              Demo password: <code>password123</code>
            </p>
          </div>
        </section>
        {notice && <Toast message={notice} />}
      </main>
    );
  }

  return (
    <main
      className={`product-shell min-h-screen text-ink ${settings.compactView ? "compact-workspace" : ""}`}
    >
      <aside className={`sidebar ${mobileNavOpen ? "open" : ""}`}>
        <Brand />
        <button
          className="close-nav icon-button"
          type="button"
          aria-label="Close navigation"
          onClick={() => setMobileNavOpen(false)}
        >
          <X size={20} />
        </button>
        <nav aria-label="Main navigation">
          <p className="nav-label">Workspace</p>
          {navItems.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              className={`nav-button ${page === id ? "active" : ""}`}
              type="button"
              onClick={() => navigate(id)}
            >
              <Icon size={18} />
              {label}
            </button>
          ))}
          <p className="nav-label">Account</p>
          {isAdmin && (
            <>
              <button
                className={`nav-button ${page === "settings" ? "active" : ""}`}
                type="button"
                onClick={() => navigate("settings")}
              >
                <Settings size={18} />
                {variantLabel("Settings", "Settings & preferences")}
              </button>
              <button
                className={`nav-button ${page === "profile" ? "active" : ""}`}
                type="button"
                onClick={() => navigate("profile")}
              >
                <UserRound size={18} />
                Profile
              </button>
            </>
          )}
        </nav>
        <div className="sidebar-footer">
          <div className="workspace-switcher">
            <span className="company-avatar">A</span>
            <div>
              <strong>Acme Inc.</strong>
              <small>Local workspace</small>
            </div>
          </div>
          <button
            className="nav-button"
            type="button"
            onClick={() => {
              window.localStorage.removeItem("acme-signed-in-email");
              setSignedInEmail("");
              setProjectEditor(undefined);
              navigate("login");
            }}
          >
            <LogOut size={18} />
            Log out
          </button>
        </div>
      </aside>
      {mobileNavOpen && (
        <button
          className="nav-backdrop"
          type="button"
          aria-label="Close navigation"
          onClick={() => setMobileNavOpen(false)}
        />
      )}
      <section className="app-main">
        <header className="app-header">
          <div className="header-left">
            <button
              className="menu-button icon-button"
              type="button"
              aria-label="Open navigation"
              onClick={() => setMobileNavOpen(true)}
            >
              <Menu size={20} />
            </button>
            {["projects", "tasks", "users"].includes(page) && (
              <div className="global-search">
                <Search size={17} />
                <input
                  aria-label="Search workspace"
                  placeholder="Search projects, tasks, members"
                  value={search}
                  onChange={(event) => {
                    setSearch(event.target.value);
                    setSearchOpen(true);
                  }}
                  onFocus={() => setSearchOpen(true)}
                />
                {searchOpen && search.trim() && (
                  <div className="global-search-results">
                    {searchResults.length ? (
                      searchResults.map((item) => (
                        <button
                          key={`${item.kind}-${item.label}`}
                          type="button"
                          onClick={() => {
                            navigate(item.page, true);
                            setSearch(item.label);
                          }}
                        >
                          <span>{item.label}</span>
                          <small>{item.kind}</small>
                        </button>
                      ))
                    ) : (
                      <p>No matching workspace items</p>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
          <div className="header-actions">
            {themeToggle}
            <div
              className="variant-control"
              ref={variantControlRef}
              onBlur={(event) => {
                if (!event.currentTarget.contains(event.relatedTarget)) {
                  setShowVariantMenu(false);
                }
              }}
            >
              <button
                ref={variantTriggerRef}
                className="variant-trigger"
                type="button"
                aria-label="DOM Variant"
                aria-haspopup="listbox"
                aria-expanded={showVariantMenu}
                aria-controls="dom-variant-options"
                onClick={() => setShowVariantMenu((current) => !current)}
                onKeyDown={(event) => {
                  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                    event.preventDefault();
                    setShowVariantMenu(true);
                  }
                }}
              >
                <span className={`variant-dot ${variant}`} aria-hidden="true" />
                <span className="variant-label">
                  {domVariants.find((item) => item.value === variant)?.label}
                </span>
                <ChevronDown size={15} aria-hidden="true" />
              </button>
              {showVariantMenu && (
                <div
                  id="dom-variant-options"
                  ref={variantMenuRef}
                  className="variant-options"
                  role="listbox"
                  aria-label="DOM Variant"
                  onKeyDown={(event) => {
                    const options = Array.from(
                      event.currentTarget.querySelectorAll('[role="option"]'),
                    );
                    const current = options.indexOf(document.activeElement);
                    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                      event.preventDefault();
                      const direction = event.key === "ArrowDown" ? 1 : -1;
                      options[(current + direction + options.length) % options.length]?.focus();
                    } else if (event.key === "Home" || event.key === "End") {
                      event.preventDefault();
                      options[event.key === "Home" ? 0 : options.length - 1]?.focus();
                    }
                  }}
                >
                  {domVariants.map((item) => (
                    <button
                      key={item.value}
                      className="variant-option"
                      type="button"
                      role="option"
                      aria-selected={item.value === variant}
                      onClick={() => {
                        setVariant(item.value);
                        setShowVariantMenu(false);
                        variantTriggerRef.current?.focus();
                      }}
                    >
                      <span className={`variant-dot ${item.value}`} aria-hidden="true" />
                      <span>{item.label}</span>
                      {item.value === variant && <Check size={15} aria-hidden="true" />}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <div className="notification-wrap" ref={notificationRef}>
              <button
                className="icon-button notification-button"
                type="button"
                aria-label="Notifications"
                aria-expanded={showNotifications}
                onClick={() => setShowNotifications((current) => !current)}
              >
                <Bell size={19} />
                {activity.some((item) => !item.read) && <span />}
              </button>
              {showNotifications && (
                <div className="notification-popover">
                  <div>
                    <strong>Notifications</strong>
                    <button
                      className="text-button"
                      type="button"
                      onClick={() =>
                        setActivity((current) =>
                          current.map((item) => ({ ...item, read: true })),
                        )
                      }
                    >
                      Mark all read
                    </button>
                  </div>
                  {activity.length ? (
                    activity.slice(0, 5).map((item) => (
                      <p key={item.id}>
                        {item.title}
                        <small>{item.context}</small>
                      </p>
                    ))
                  ) : (
                    <p>No recent changes</p>
                  )}
                </div>
              )}
            </div>
            <button
              className="profile-button"
              type="button"
              onClick={() => {
                if (isAdmin) navigate("profile");
              }}
              disabled={!isAdmin}
            >
              <span>{initials(signedInMember?.name || profile.name)}</span>
              <div>
                <strong>{signedInMember?.name || profile.name}</strong>
                <small>{signedInMember?.role || "Admin"}</small>
              </div>
            </button>
          </div>
        </header>
        <div className="page-content">
          {page === "dashboard" && (
            <DashboardPage
              projects={projects}
              users={users}
              tasks={tasks}
              activity={activity}
              navigate={navigate}
              createProject={() => {
                if (!isAdmin) return;
                setProjectEditor(null);
                navigate("projects");
              }}
              canManageProjects={isAdmin}
            />
          )}
          {page === "projects" && (
            <ProjectsPage
              projects={projects}
              users={users}
              tasks={tasks}
              search={search}
              editor={projectEditor}
              setEditor={setProjectEditor}
              saveProject={saveProject}
              deleteProject={deleteProject}
              openTasks={(id) => {
                setTaskProjectFilter(id);
                navigate("tasks");
              }}
              variantLabel={variantLabel}
              variant={variant}
              canManageProjects={isAdmin}
            />
          )}
          {page === "tasks" && (
            <TasksPage
              tasks={tasks}
              projects={projects}
              users={users}
              search={search}
              projectFilter={taskProjectFilter}
              setProjectFilter={setTaskProjectFilter}
              showCompleted={settings.showCompletedTasks}
              taskSort={settings.taskSort || "added"}
              saveTask={saveTask}
              deleteTask={deleteTask}
              toggleTask={toggleTask}
              canDeleteTasks={isAdmin}
              canAssignAdmin={isAdmin}
              adminNames={adminNames}
            />
          )}
          {page === "users" && (
            <UsersPage
              users={users}
              search={search}
              setSearch={setSearch}
              saveUser={saveUser}
              deleteUser={deleteUser}
              variantLabel={variantLabel}
              variant={variant}
              canManageMembers={isAdmin}
            />
          )}
          {page === "billing" && <BillingPage plan={plan} setPlan={setPlan} showNotice={showNotice} />}
          {page === "playground" && (
            <PlaygroundPage state={playground} setState={setPlayground} />
          )}
          {page === "settings" && (
            <SettingsPage
              settings={settings}
              setSettings={setSettings}
            />
          )}
          {page === "profile" && (
            <ProfilePage
              profile={profile}
              setProfile={setProfile}
              showNotice={showNotice}
              recordActivity={recordActivity}
            />
          )}
        </div>
      </section>
      {notice && <Toast message={notice} />}
    </main>
  );
}

function initials(name) {
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");
}

function Brand({ light = false }) {
  return (
    <div className={`brand ${light ? "brand-light" : ""}`}>
      <span className="brand-mark">
        <Sparkles size={18} />
      </span>
      Acme Projects
    </div>
  );
}

function PageHeading({ title, action }) {
  return (
    <>
      <h1 className="sr-only">{title}</h1>
      {action && <div className="page-actions">{action}</div>}
    </>
  );
}

function DashboardPage({
  projects,
  users,
  tasks,
  activity,
  navigate,
  createProject,
  canManageProjects,
}) {
  const openTasks = tasks.filter((task) => task.status !== "Done").length;
  const completed = tasks.filter((task) => task.status === "Done").length;
  return (
    <>
      <PageHeading
        eyebrow="Workspace overview"
        title="Dashboard"
        description="A live view of your projects, tasks, and team."
        action={canManageProjects && (
          <button type="button" onClick={createProject}>
            <Plus size={17} />
            Create Project
          </button>
        )}
      />
      <section className="metric-grid" aria-label="Workspace overview">
        <Metric
          icon={FolderKanban}
          label="Active projects"
          value={
            projects.filter((project) => project.status !== "Complete").length
          }
          trend="In delivery"
          tone="blue"
        />
        <Metric
          icon={Users}
          label="Team members"
          value={users.length}
          trend="Workspace members"
          tone="green"
        />
        <Metric
          icon={CheckCircle2}
          label="Tasks completed"
          value={completed}
          trend={`Of ${tasks.length} tasks`}
          tone="violet"
        />
        <Metric
          icon={ClipboardList}
          label="Open tasks"
          value={openTasks}
          trend="Need action"
          tone="amber"
        />
      </section>
      <section className="dashboard-grid">
        <article className="surface project-overview">
          <div className="surface-heading">
            <div>
              <h2>Project overview</h2>
              <p>Progress across your initiatives</p>
            </div>
            <button
              className="text-button"
              type="button"
              onClick={() => navigate("projects")}
            >
              View all
            </button>
          </div>
          <div className="project-list">
            {projects.length ? (
              projects
                .slice(0, 4)
                .map((project) => (
                  <ProjectRow key={project.id} project={project} />
                ))
            ) : (
              <EmptyMessage message="No projects yet. Create your first project to get started." />
            )}
          </div>
        </article>
        <article className="surface activity-feed">
          <div className="surface-heading">
            <div>
              <h2>Recent activity</h2>
              <p>Changes in this local workspace</p>
            </div>
            <Activity size={18} />
          </div>
          {activity.length ? (
            <ul>
              {activity.slice(0, 5).map((item) => (
                <ActivityItem key={item.id} item={item} />
              ))}
            </ul>
          ) : (
            <EmptyMessage message="Workspace changes will appear here." />
          )}
        </article>
      </section>
    </>
  );
}

function Metric({ icon: Icon, label, value, trend, tone }) {
  return (
    <article className={`metric metric-${tone}`}>
      <div className="metric-top">
        <p>{label}</p>
        <span className={`metric-icon ${tone}`}>
          <Icon size={19} aria-hidden="true" />
        </span>
      </div>
      <strong>{value}</strong>
      <div className="metric-foot">
        <span className="metric-dot" aria-hidden="true" />
        <small>{trend}</small>
      </div>
    </article>
  );
}

function ProjectRow({ project }) {
  return (
    <div className="project-row">
      <span className="project-icon">
        <BriefcaseBusiness size={18} />
      </span>
      <div className="project-copy">
        <div>
          <strong>{project.name}</strong>
          <span
            className={`status-tag ${project.status.toLowerCase().replaceAll(" ", "-")}`}
          >
            {project.status}
          </span>
        </div>
        <small>
          {project.owner} · Updated {project.updated}
        </small>
        <div className="progress-track">
          <span style={{ width: `${project.progress}%` }} />
        </div>
      </div>
      <b>{project.progress}%</b>
    </div>
  );
}

function ActivityItem({ item }) {
  return (
    <li>
      <span className="activity-avatar">{initials(item.context)}</span>
      <div>
        <strong>{item.title}</strong>
        <small>
          {item.context} · {new Date(item.at).toLocaleString()}
        </small>
      </div>
    </li>
  );
}

function ProjectsPage({
  projects,
  users,
  tasks,
  search,
  editor,
  setEditor,
  saveProject,
  deleteProject,
  openTasks,
  variantLabel,
  variant,
  canManageProjects,
}) {
  const [statusFilter, setStatusFilter] = useState("All statuses");
  const visible = projects.filter(
    (project) =>
      project.name.toLowerCase().includes(search.toLowerCase()) &&
      (statusFilter === "All statuses" || project.status === statusFilter),
  );
  return (
    <>
      <PageHeading
        eyebrow="Delivery"
        title="Projects"
        description="Manage ownership, progress, and delivery health."
        action={canManageProjects && (
          <button type="button" onClick={() => setEditor(null)}>
            <Plus size={17} />
            {variantLabel("Create Project", "New Project")}
          </button>
        )}
      />
      <div className="collection-toolbar">
        <select
          aria-label="Filter projects by status"
          value={statusFilter}
          onChange={(event) => setStatusFilter(event.target.value)}
        >
          <option>All statuses</option>
          <option>In progress</option>
          <option>Not Started</option>
          <option>Complete</option>
        </select>
      </div>
      <section className="project-grid" aria-label="Active Projects">
        {visible.map((project) => (
          <article className="project-card" key={project.id}>
            <div className="project-card-top">
              <span className="project-icon large">
                <FolderKanban size={20} />
              </span>
              {canManageProjects && (
                <div className="item-actions">
                  <button
                    className="icon-button"
                    type="button"
                    aria-label={`Edit ${project.name}`}
                    title="Edit project"
                    onClick={() => setEditor(project)}
                  >
                    <Pencil size={17} />
                  </button>
                  <button
                    className="icon-button danger-icon"
                    type="button"
                    aria-label={`Delete ${project.name}`}
                    title="Delete project"
                    onClick={() => deleteProject(project)}
                  >
                    <Trash2 size={17} />
                  </button>
                </div>
              )}
            </div>
            <h2>{project.name}</h2>
            <p>Owned by {project.owner}</p>
            <div className="project-meta">
              <span
                className={`status-tag ${project.status.toLowerCase().replaceAll(" ", "-")}`}
              >
                {project.status}
              </span>
              <small>Updated {project.updated}</small>
            </div>
            <div className="progress-label">
              <span>Progress</span>
              <strong>{project.progress}%</strong>
            </div>
            <div className="progress-track">
              <span style={{ width: `${project.progress}%` }} />
            </div>
            <button
              className="text-button project-tasks-link"
              type="button"
              onClick={() => openTasks(project.id)}
            >
              View tasks (
              {tasks.filter((task) => task.projectId === project.id).length})
            </button>
          </article>
        ))}
      </section>
      {!visible.length && (
        <EmptyMessage message="No projects match this view." />
      )}
      {canManageProjects && editor !== undefined && (
        <ProjectEditor
          key={editor?.id || "new"}
          project={editor}
          users={users}
          onClose={() => setEditor(undefined)}
          onSave={saveProject}
          variantLabel={variantLabel}
          variant={variant}
        />
      )}
    </>
  );
}

function ProjectEditor({
  project,
  users,
  onClose,
  onSave,
  variantLabel,
  variant,
}) {
  const [draft, setDraft] = useState(
    project || {
      name: "",
      owner: "Neev Badu",
      progress: 0,
      status: "In progress",
    },
  );
  const label = project
    ? "Save Project"
    : variantLabel("Create Project", "New Project");
  return (
    <Modal
      title={
        project ? "Edit Project" : variantLabel("Create Project", "New Project")
      }
      description="Set the project owner and delivery status."
      onClose={onClose}
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onSave(draft);
        }}
      >
        <label htmlFor="project-name">Project Name</label>
        <input
          id="project-name"
          aria-label="Project Name"
          value={draft.name}
          onChange={(event) => setDraft({ ...draft, name: event.target.value })}
          required
        />
        <label htmlFor="project-owner">Project Owner</label>
        <select
          id="project-owner"
          value={draft.owner}
          onChange={(event) =>
            setDraft({ ...draft, owner: event.target.value })
          }
        >
          {["Neev Badu", ...users.map((user) => user.name)]
            .filter((name, index, names) => names.indexOf(name) === index)
            .map((name) => (
              <option key={name}>{name}</option>
            ))}
        </select>
        <label htmlFor="project-status">Status</label>
        <select
          id="project-status"
          value={draft.status}
          onChange={(event) =>
            setDraft({
              ...draft,
              status: event.target.value,
              progress:
                event.target.value === "Complete"
                  ? 100
                  : event.target.value === "Not Started"
                    ? 0
                    : draft.progress,
            })
          }
        >
          <option>In progress</option>
          <option>Not Started</option>
          <option>Complete</option>
        </select>
        <div className="range-heading">
          <label htmlFor="project-progress">Progress (%)</label>
          <output htmlFor="project-progress">{draft.progress}%</output>
        </div>
        <input
          id="project-progress"
          className="progress-slider"
          type="range"
          min="0"
          max="100"
          step="1"
          value={draft.progress}
          disabled={draft.status !== "In progress"}
          onChange={(event) =>
            setDraft({ ...draft, progress: Number(event.target.value) })
          }
          style={{ "--range-progress": `${draft.progress}%` }}
        />
        <div className="modal-actions">
          <button className="secondary-button" type="button" onClick={onClose}>
            Cancel
          </button>
          <button
            id={
              project
                ? "save-project-button"
                : variant === "changed"
                  ? "new-project-button"
                  : "create-project-button"
            }
            type="submit"
          >
            {label}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function TasksPage({
  tasks,
  projects,
  users,
  search,
  projectFilter,
  setProjectFilter,
  showCompleted,
  taskSort,
  saveTask,
  deleteTask,
  toggleTask,
  canDeleteTasks,
  canAssignAdmin,
  adminNames,
}) {
  const [statusFilter, setStatusFilter] = useState("All statuses");
  const [editor, setEditor] = useState(undefined);
  const visible = tasks.filter(
    (task) =>
      task.name.toLowerCase().includes(search.toLowerCase()) &&
      (projectFilter === "all" || task.projectId === projectFilter) &&
      (statusFilter === "All statuses" || task.status === statusFilter) &&
      (showCompleted || task.status !== "Done"),
  );
  if (taskSort === "priority") {
    const rank = { Critical: 0, High: 1, Medium: 2, Low: 3 };
    visible.sort((a, b) => (rank[a.priority] ?? 4) - (rank[b.priority] ?? 4));
  } else if (taskSort === "dueDate") {
    visible.sort((a, b) =>
      (a.dueDate || "9999-12-31").localeCompare(b.dueDate || "9999-12-31"),
    );
  }
  return (
    <>
      <PageHeading
        eyebrow="Delivery"
        title="Tasks"
        description="Track the work behind every project."
        action={
          <button
            type="button"
            onClick={() => setEditor(null)}
            disabled={!projects.length}
          >
            <Plus size={17} />
            Add Task
          </button>
        }
      />
      <div className="collection-toolbar">
        <div className="collection-filters">
          <select
            aria-label="Filter tasks by project"
            value={projectFilter}
            onChange={(event) => setProjectFilter(event.target.value)}
          >
            <option value="all">All projects</option>
            {projects.map((project) => (
              <option key={project.id} value={project.id}>
                {project.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter tasks by status"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
          >
            <option>All statuses</option>
            <option>To do</option>
            <option>In progress</option>
            <option>Done</option>
          </select>
        </div>
      </div>
      <section className="surface task-list" aria-label="Tasks">
        {visible.length ? (
          visible.map((task) => (
            <article className="task-row" key={task.id}>
              <input
                type="checkbox"
                aria-label={`Complete ${task.name}`}
                checked={task.status === "Done"}
                onChange={() => toggleTask(task)}
              />
              <div>
                <strong className={task.status === "Done" ? "done-task" : ""}>
                  {task.name}
                </strong>
                <small>
                  {projects.find((project) => project.id === task.projectId)
                    ?.name || "Unassigned project"}{" "}
                  · {task.assignee || "Unassigned"}
                  {task.dueDate ? ` · Due ${task.dueDate}` : ""}
                </small>
              </div>
              <span
                className={`status-tag ${task.status.toLowerCase().replaceAll(" ", "-")}`}
              >
                {task.status}
              </span>
              <span className={`priority-tag ${task.priority.toLowerCase()}`}>
                {task.priority}
              </span>
              <div className="item-actions">
                <button
                  className="icon-button"
                  type="button"
                  aria-label={`Edit task ${task.name}`}
                  title="Edit task"
                  onClick={() => setEditor(task)}
                >
                  <Pencil size={17} />
                </button>
                {canDeleteTasks && (
                  <button
                    className="icon-button danger-icon"
                    type="button"
                    aria-label={`Delete task ${task.name}`}
                    title="Delete task"
                    onClick={() => deleteTask(task)}
                  >
                    <Trash2 size={17} />
                  </button>
                )}
              </div>
            </article>
          ))
        ) : (
          <EmptyMessage message="No tasks match this view." />
        )}
      </section>
      {editor !== undefined && (
        <TaskEditor
          key={editor?.id || "new"}
          task={editor}
          projects={projects}
          users={users}
          adminNames={adminNames}
          canAssignAdmin={canAssignAdmin}
          defaultProject={projectFilter}
          onClose={() => setEditor(undefined)}
          onSave={(draft) => {
            if (saveTask(draft)) setEditor(undefined);
          }}
        />
      )}
    </>
  );
}

function TaskEditor({
  task,
  projects,
  users,
  adminNames,
  canAssignAdmin,
  defaultProject,
  onClose,
  onSave,
}) {
  const [draft, setDraft] = useState(
    task || {
      name: "",
      projectId: defaultProject === "all" ? projects[0]?.id : defaultProject,
      assignee: "",
      priority: "Medium",
      status: "To do",
      dueDate: "",
    },
  );
  return (
    <Modal
      title={task ? "Edit Task" : "Add Task"}
      description="Keep the project work current."
      onClose={onClose}
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onSave(draft);
        }}
      >
        <label htmlFor="task-name">Task Name</label>
        <input
          id="task-name"
          value={draft.name}
          onChange={(event) => setDraft({ ...draft, name: event.target.value })}
          required
        />
        <label htmlFor="task-project">Project</label>
        <select
          id="task-project"
          value={draft.projectId}
          onChange={(event) =>
            setDraft({ ...draft, projectId: event.target.value })
          }
        >
          {projects.map((project) => (
            <option value={project.id} key={project.id}>
              {project.name}
            </option>
          ))}
        </select>
        <label htmlFor="task-assignee">Assignee</label>
        <select
          id="task-assignee"
          value={draft.assignee}
          onChange={(event) =>
            setDraft({ ...draft, assignee: event.target.value })
          }
        >
          <option value="">Unassigned</option>
          {!canAssignAdmin && adminNames.includes(draft.assignee) && (
            <option value={draft.assignee} disabled>
              {draft.assignee} (Admin)
            </option>
          )}
          {[
            ...users
              .filter((user) => canAssignAdmin || user.role !== "Admin")
              .map((user) => user.name),
            ...(canAssignAdmin ? ["Neev Badu"] : []),
          ]
            .filter((name, index, names) => names.indexOf(name) === index)
            .map((name) => (
              <option key={name}>{name}</option>
            ))}
        </select>
        <label htmlFor="task-priority">Priority</label>
        <select
          id="task-priority"
          value={draft.priority}
          onChange={(event) =>
            setDraft({ ...draft, priority: event.target.value })
          }
        >
          <option>Low</option>
          <option>Medium</option>
          <option>High</option>
          <option>Critical</option>
        </select>
        <label htmlFor="task-status">Status</label>
        <select
          id="task-status"
          value={draft.status}
          onChange={(event) =>
            setDraft({ ...draft, status: event.target.value })
          }
        >
          <option>To do</option>
          <option>In progress</option>
          <option>Done</option>
        </select>
        <label htmlFor="task-due">Due date</label>
        <input
          id="task-due"
          type="date"
          value={draft.dueDate}
          onChange={(event) =>
            setDraft({ ...draft, dueDate: event.target.value })
          }
        />
        <div className="modal-actions">
          <button className="secondary-button" type="button" onClick={onClose}>
            Cancel
          </button>
          <button type="submit">{task ? "Save Task" : "Add Task"}</button>
        </div>
      </form>
    </Modal>
  );
}

function UsersPage({
  users,
  search,
  setSearch,
  saveUser,
  deleteUser,
  variantLabel,
  variant,
  canManageMembers,
}) {
  const [roleFilter, setRoleFilter] = useState("All roles");
  const [editor, setEditor] = useState(undefined);
  const visible = users.filter(
    (user) =>
      `${user.name} ${user.email}`
        .toLowerCase()
        .includes(search.toLowerCase()) &&
      (roleFilter === "All roles" || user.role === roleFilter),
  );
  return (
    <>
      <PageHeading
        eyebrow="Workspace"
        title="Users"
        description="Manage access, roles, and invitations for your team."
        action={canManageMembers && (
          <button type="button" onClick={() => setEditor(null)}>
            <Plus size={17} />
            {variantLabel("Add User", "New User")}
          </button>
        )}
      />
      <section className="surface table-surface">
        <div className="section-title">
          <div>
            <h2>Team Members</h2>
            <p>
              {visible.length} of {users.length} people
            </p>
          </div>
        </div>
        <div className="table-toolbar">
          <div className="search-field">
            <Search size={17} />
            <input
              aria-label="Search users"
              placeholder="Search members"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          <select
            aria-label="Filter by role"
            value={roleFilter}
            onChange={(event) => setRoleFilter(event.target.value)}
          >
            <option>All roles</option>
            <option>Admin</option>
            <option>Developer</option>
            <option>QA Engineer</option>
            <option>Designer</option>
          </select>
        </div>
        <div className={`data-table ${canManageMembers ? "" : "read-only"}`}>
          <div className="table-row table-head">
            <span>Member</span>
            <span>Role</span>
            {canManageMembers && <span>Actions</span>}
          </div>
          {visible.map((user) => (
            <div className="table-row" key={user.email}>
              <div className="member-cell">
                <span className="user-avatar">{initials(user.name)}</span>
                <div>
                  <strong>{user.name}</strong>
                  <small>{user.email}</small>
                </div>
              </div>
              <span>{user.role}</span>
              {canManageMembers && (
                <div className="item-actions">
                  <button
                    className="icon-button"
                    type="button"
                    aria-label={`Edit ${user.name}`}
                    title="Edit member"
                    onClick={() => setEditor(user)}
                  >
                    <Pencil size={17} />
                  </button>
                  <button
                    className="icon-button danger-icon"
                    type="button"
                    aria-label={`Remove ${user.name}`}
                    title="Remove member"
                    onClick={() => deleteUser(user)}
                  >
                    <Trash2 size={17} />
                  </button>
                </div>
              )}
            </div>
          ))}
          {!visible.length && (
            <EmptyMessage message="No members match this view." />
          )}
        </div>
      </section>
      {canManageMembers && editor !== undefined && (
        <UserEditor
          key={editor?.email || "new"}
          user={editor}
          onClose={() => setEditor(undefined)}
          onSave={(draft) => {
            if (saveUser(draft, editor?.email)) setEditor(undefined);
          }}
          variantLabel={variantLabel}
          variant={variant}
        />
      )}
    </>
  );
}

function UserEditor({ user, onClose, onSave, variantLabel, variant }) {
  const [draft, setDraft] = useState(
    user || { name: "", email: "", role: "Developer", status: "Invited" },
  );
  const label = user ? "Save Member" : variantLabel("Add User", "New User");
  return (
    <Modal
      title={user ? "Edit Member" : label}
      description={
        user
          ? "Update this member's access."
          : "Add a teammate to this local workspace."
      }
      onClose={onClose}
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onSave(draft);
        }}
      >
        <label htmlFor="new-user-name">Name</label>
        <input
          id="new-user-name"
          aria-label="Name"
          value={draft.name}
          onChange={(event) => setDraft({ ...draft, name: event.target.value })}
          required
        />
        <label htmlFor="new-user-email">User Email</label>
        <input
          id="new-user-email"
          aria-label="User Email"
          type="email"
          value={draft.email}
          onChange={(event) =>
            setDraft({ ...draft, email: event.target.value })
          }
          required
        />
        <label htmlFor="new-user-role">Role</label>
        <select
          id="new-user-role"
          value={draft.role}
          onChange={(event) => setDraft({ ...draft, role: event.target.value })}
        >
          <option>Developer</option>
          <option>QA Engineer</option>
          <option>Designer</option>
          <option>Admin</option>
        </select>
        <div className="modal-actions">
          <button className="secondary-button" type="button" onClick={onClose}>
            Cancel
          </button>
          <button
            id={
              user
                ? "save-user-button"
                : variant === "changed"
                  ? "new-user-button"
                  : "add-user-button"
            }
            type="submit"
          >
            {label}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function BillingPage({ plan, setPlan, showNotice }) {
  return <><PageHeading eyebrow="Workspace" title="Billing" description="Manage your subscription, usage, and payment details." /><section className="billing-grid"><article className="surface plan-card"><div><span className="plan-icon"><Building2 size={21} /></span><p>Current Plan</p><h2>{plan}</h2><span className="plan-price">$29 <small>/ member / month</small></span></div><button type="button" onClick={() => { const next = plan === "Pro" ? "Business" : "Pro"; setPlan(next); showNotice(`Plan changed to ${next}.`); }}>Update Plan</button></article><article className="surface usage-card"><div className="surface-heading"><div><h2>Monthly usage</h2><p>September 1–30</p></div><strong>68%</strong></div><div className="usage-bar"><span /></div><div className="usage-labels"><span>6,842 of 10,000 test runs</span><span>3,158 remaining</span></div></article></section><section className="surface payment-card"><div className="surface-heading"><div><h2>Payment Method</h2><p>Your default method for subscription charges.</p></div><button className="secondary-button" type="button" onClick={() => showNotice("Payment method editor opened.")}>Edit</button></div><div className="payment-method"><span className="card-brand">VISA</span><div><strong>Visa ending in 4242</strong><small>Expires 09/29</small></div></div></section></>;
}

function SettingsPage({ settings, setSettings }) {
  const options = [
    ["compactView", "Compact view", "Reduce card and row spacing to show more items without changing data."],
    [
      "showCompletedTasks",
      "Show completed tasks",
      "Include completed work in task lists.",
    ],
    [
      "confirmDeletes",
      "Confirm deletions",
      "Ask before removing projects, tasks, or members.",
    ],
  ];
  return (
    <>
      <PageHeading
        eyebrow="Preferences"
        title="Settings"
        description="Choose how this workspace behaves."
      />
      <section className="surface settings-surface">
        <div className="settings-header">
          <h2>Workspace preferences</h2>
          <p>Changes save automatically in this browser.</p>
        </div>
        {options.map(([key, label, description]) => (
          <label className="setting-row" key={key}>
            <div>
              <strong>{label}</strong>
              <span>{description}</span>
            </div>
            <input
              id={`setting-${key}`}
              aria-label={label}
              type="checkbox"
              checked={settings[key]}
              onChange={() =>
                setSettings((current) => ({ ...current, [key]: !current[key] }))
              }
            />
            <i />
          </label>
        ))}
        <div className="setting-select-row">
          <div>
            <label htmlFor="setting-home-page">Start page</label>
            <span>Open this page after sign-in.</span>
          </div>
          <select
            id="setting-home-page"
            value={settings.homePage || "dashboard"}
            onChange={(event) =>
              setSettings((current) => ({ ...current, homePage: event.target.value }))
            }
          >
            <option value="dashboard">Dashboard</option>
            <option value="projects">Projects</option>
            <option value="tasks">Tasks</option>
          </select>
        </div>
        <div className="setting-select-row">
          <div>
            <label htmlFor="setting-task-sort">Task order</label>
            <span>Set the default order of the Tasks list.</span>
          </div>
          <select
            id="setting-task-sort"
            value={settings.taskSort || "added"}
            onChange={(event) =>
              setSettings((current) => ({ ...current, taskSort: event.target.value }))
            }
          >
            <option value="added">As added</option>
            <option value="priority">Priority first</option>
            <option value="dueDate">Due soonest</option>
          </select>
        </div>
      </section>
    </>
  );
}

function ProfilePage({ profile, setProfile, showNotice, recordActivity }) {
  const [draft, setDraft] = useState(profile);
  return (
    <>
      <PageHeading
        eyebrow="Account"
        title="Profile"
        description="Update your workspace identity."
      />
      <section className="surface profile-surface">
        <div className="profile-intro">
          <span className="profile-avatar-large">{initials(profile.name)}</span>
          <div>
            <h2>{profile.name}</h2>
            <p>{profile.title} at Acme Inc.</p>
          </div>
        </div>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            setProfile(draft);
            recordActivity("Updated profile details", "Account");
            showNotice("Profile saved.");
          }}
        >
          <div className="form-grid">
            <div>
              <label htmlFor="profile-name">Name</label>
              <input
                id="profile-name"
                aria-label="Name"
                value={draft.name}
                onChange={(event) =>
                  setDraft({ ...draft, name: event.target.value })
                }
                required
              />
            </div>
            <div>
              <label htmlFor="profile-title">Job Title</label>
              <input
                id="profile-title"
                aria-label="Job Title"
                value={draft.title}
                onChange={(event) =>
                  setDraft({ ...draft, title: event.target.value })
                }
                required
              />
            </div>
          </div>
          <label htmlFor="profile-email">Profile Email</label>
          <input
            id="profile-email"
            aria-label="Profile Email"
            type="email"
            value={draft.email}
            onChange={(event) =>
              setDraft({ ...draft, email: event.target.value })
            }
            required
          />
          <div className="form-actions">
            <button type="submit">Save Profile</button>
          </div>
        </form>
      </section>
    </>
  );
}

function PlaygroundPage({ state, setState }) {
  function update(key, value) {
    setState((current) => ({ ...current, [key]: value }));
  }
  function reset() {
    setState({
      name: "Smoke test",
      notes: "",
      priority: "Medium",
      requiresApproval: false,
      counter: 0,
      hoverDetected: false,
    });
  }
  return (
    <>
      <PageHeading
        eyebrow="Automation lab"
        title="QA Playground"
        description="Exercise form, pointer, keyboard, and state assertions."
        action={
          <button type="button" onClick={reset}>
            Reset Playground
          </button>
        }
      />
      <section className="playground-grid">
        <article className="surface playground-form">
          <div className="surface-heading">
            <div>
              <h2>Scenario controls</h2>
              <p>A stable test surface for the action engine.</p>
            </div>
          </div>
          <label htmlFor="scenario-name">Scenario Name</label>
          <input
            id="scenario-name"
            value={state.name}
            onChange={(event) => update("name", event.target.value)}
          />
          <label htmlFor="test-notes">Test Notes</label>
          <textarea
            id="test-notes"
            value={state.notes}
            onChange={(event) => update("notes", event.target.value)}
            placeholder="Add execution notes"
          />
          <label htmlFor="scenario-priority">Priority</label>
          <select
            id="scenario-priority"
            value={state.priority}
            onChange={(event) => update("priority", event.target.value)}
          >
            <option>Low</option>
            <option>Medium</option>
            <option>High</option>
            <option>Critical</option>
          </select>
          <label className="playground-check" htmlFor="requires-approval">
            <input
              id="requires-approval"
              type="checkbox"
              checked={state.requiresApproval}
              onChange={(event) =>
                update("requiresApproval", event.target.checked)
              }
            />
            <span>
              <strong>Requires approval</strong>
              <small>Pause this scenario for human review.</small>
            </span>
          </label>
        </article>
        <article className="surface interaction-lab">
          <div className="surface-heading">
            <div>
              <h2>Interaction lab</h2>
              <p>Observable outcomes for pointer and state actions.</p>
            </div>
          </div>
          <div className="counter-panel">
            <span>Counter</span>
            <output aria-label="Counter value">{state.counter}</output>
            <button
              type="button"
              onClick={() => update("counter", state.counter + 1)}
            >
              Increment counter
            </button>
          </div>
          <button
            className="hover-target"
            type="button"
            onMouseEnter={() => update("hoverDetected", true)}
          >
            Hover target
          </button>
          <p
            className={`hover-result ${state.hoverDetected ? "visible" : ""}`}
            aria-label="Hover result"
          >
            {state.hoverDetected ? "Hover detected" : "Waiting for hover"}
          </p>
          <div className="playground-actions">
            <button type="button" disabled>
              Archive scenario
            </button>
            <button className="secondary-button" type="button" onClick={reset}>
              Reset controls
            </button>
          </div>
        </article>
      </section>
    </>
  );
}

function EmptyMessage({ message }) {
  return <p className="empty-message">{message}</p>;
}

function Modal({ title, description, onClose, children }) {
  const dialogRef = useRef(null);

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    const previousOverflow = document.body.style.overflow;
    dialog.showModal();
    dialog.querySelector("input, select, textarea")?.focus();
    document.body.style.overflow = "hidden";
    return () => {
      dialog.close();
      document.body.style.overflow = previousOverflow;
    };
  }, []);

  return (
    <dialog
      ref={dialogRef}
      className="modal"
      aria-labelledby="modal-title"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onKeyDown={(event) => {
        if (event.key !== "Tab") return;
        const controls = [...event.currentTarget.querySelectorAll(
          "button:enabled, input:enabled, select:enabled, textarea:enabled, a[href], [tabindex='0']",
        )].filter((element) => element.getClientRects().length);
        const first = controls[0];
        const last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first?.focus();
        }
      }}
      onMouseDown={(event) => {
        if (event.target !== event.currentTarget) return;
        const bounds = event.currentTarget.getBoundingClientRect();
        if (event.clientX < bounds.left || event.clientX > bounds.right ||
            event.clientY < bounds.top || event.clientY > bounds.bottom) onClose();
      }}
    >
        <div className="modal-heading">
          <div>
            <h2 id="modal-title">{title}</h2>
            <p>{description}</p>
          </div>
          <button
            className="icon-button"
            type="button"
            aria-label="Close dialog"
            onClick={onClose}
          >
            <X size={19} />
          </button>
        </div>
        {children}
    </dialog>
  );
}

function Toast({ message }) {
  return (
    <div className="toast" role="status">
      <span>
        <Check size={15} />
      </span>
      {message}
    </div>
  );
}

createRoot(document.getElementById("root")).render(<App />);
