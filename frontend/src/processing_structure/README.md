# Shared Processing UI — AIBrandPlus

A frontend-only global processing layer with two visual modes:

1. **AI creation** — `/processing_robot.gif`
2. **Normal loading / buffering** — `/processing_normal.gif`

No database, backend task table, Redis, SSE, or new npm dependency is required for this version.

## Folder

Copy `processing_structure/` into `frontend/src/`:

```text
frontend/
├── public/
│   ├── processing_robot.gif
│   └── processing_normal.gif
└── src/
    └── processing_structure/
        ├── ProcessingContext.jsx
        ├── components/
        │   ├── GlobalProcessing.jsx
        │   └── ProcessingAnimation.jsx
        ├── hooks/
        │   └── useProcessing.js
        └── styles/
            └── processing.css
```

The GIF assets are served by Vite from the public root. Do not import them as `./public/...`.
Ensure filenames and casing match exactly.

## Mount once in the application

Wrap your app routes with the provider and mount the global display once. Integrate this into your existing `App.jsx`; do not replace your router or unrelated app setup.

```jsx
import { ProcessingProvider } from "./processing_structure/ProcessingContext";
import GlobalProcessing from "./processing_structure/components/GlobalProcessing";

export default function App() {
  return (
    <ProcessingProvider>
      {/* Keep your existing router and route definitions here. */}
      <YourExistingRoutes />
      <GlobalProcessing />
    </ProcessingProvider>
  );
}
```

If your routes already live under `BrowserRouter`, preserve the existing router placement. `ProcessingProvider` should wrap the pages that call the processing hook; `GlobalProcessing` should be rendered once inside that provider.

## AI creation usage

```jsx
import useProcessing from "../processing_structure/hooks/useProcessing";

const processing = useProcessing();

async function generateSomething() {
  const task = processing.startAI({
    title: "Creating your design",
    message: "The AI is preparing your result.",
  });

  try {
    const result = await api.generate();
    task.complete({
      title: "Your design is ready",
      message: "Generation completed successfully.",
    });
    return result;
  } catch (error) {
    task.fail({
      title: "Generation failed",
      message: error?.message || "Please try again.",
    });
    throw error;
  }
}
```

`processing.start(options)` remains supported for existing AI processing consumers.

## Normal database/API loading

Use this for fetches that are not AI creation: opening history, loading dashboard data, retrieving business details, etc.

```jsx
const processing = useProcessing();

async function loadHistory() {
  const task = processing.startLoading({
    title: "Loading history",
    message: "Retrieving your previous results.",
  });

  try {
    const result = await api.getHistory();
    task.complete({
      title: "History loaded",
      message: "Your previous results are ready.",
      dismissAfterMs: 250,
    });
    return result;
  } catch (error) {
    task.fail({
      title: "Unable to load history",
      message: error?.message || "Please try again.",
    });
    throw error;
  }
}
```

## Automatic run wrapper

```jsx
const result = await processing.runAI(
  {
    title: "Generating content",
    success: { title: "Content ready", message: "Your content was generated." },
    errorTitle: "Generation failed",
  },
  () => api.generateContent()
);

const history = await processing.runLoading(
  { title: "Loading history" },
  () => api.getHistory()
);
```

The wrapper automatically settles the task and rethrows errors for existing page-level handling.

## Behavior / engineering notes

- One provider is the source of truth for global processing display.
- `startAI` selects the robot GIF; `startLoading` selects the normal GIF.
- `start` and `run` accept `type: "normal"` to make gradual migration easier.
- Uses a short appearance delay to avoid flicker for quick requests.
- Supports `update`, `complete`, `fail`, `cancel`, and `dismiss`.
- No simulated percent. Without a real numeric `progress`, the bar is indeterminate.
- A high-priority task may own the overlay while concurrent tasks remain tracked in memory.
- Processing state is intentionally in-memory only. A full page reload clears it; this is expected for this database-free UI layer.
- For local validation or short operations, do validation before starting the overlay.
- Always settle the task in `try/catch/finally` patterns. Avoid starting a task that can be abandoned by a return path.
- The UI overlay does not stop the user from triggering backend work by itself. Disable the relevant action while its operation is active if duplicate requests are not allowed.

## Suggested app-wide convention

| Operation | API |
|---|---|
| AI website/content/image creation | `processing.startAI()` |
| AI edit/regeneration | `processing.startAI()` |
| Loading dashboard/database content | `processing.startLoading()` |
| Fetching history/details | `processing.startLoading()` |
| Non-blocking background refresh | Prefer a local inline indicator rather than a full-screen overlay |

The full-screen global indicator should be reserved for operations where blocking interaction is appropriate. For small in-place refreshes, use a local skeleton or inline spinner to keep the experience responsive.
