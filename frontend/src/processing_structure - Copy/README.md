# Global Processing UI — AI Brand Pro

This package adds a reusable, minimal processing overlay under `src/processing_structure/`.
It does not change API calls, route behaviour, or backend execution. It is the frontend
presentation layer only.

## Included structure

```text
src/processing_structure/
├── ProcessingContext.jsx
├── components/
│   ├── GlobalProcessing.jsx
│   └── ProcessingAnimation.jsx
├── hooks/
│   └── useProcessing.js
└── styles/
    └── processing.css
```

## 1. Install files

Copy the `processing_structure` folder into `frontend/src/`.

Replace your existing `frontend/src/App.jsx` with the supplied `App.jsx`.
The only App.jsx changes are:
- import `ProcessingProvider`
- import `GlobalProcessing`
- wrap `AppRoutes` with the provider and mount the global overlay inside `BrowserRouter`

Keep your existing `main.jsx`, `App.css`, `index.css`, routing, and page files unchanged.

## 2. Use it in any page

```jsx
import useProcessing from "../processing_structure/hooks/useProcessing";

export default function YourPage() {
  const processing = useProcessing();

  const generateWebsite = async () => {
    const task = processing.start({
      title: "Creating your website",
      message: "We're preparing your website. This may take a moment.",
    });

    try {
      const result = await websiteApi.generate();
      task.complete({
        title: "Your website is ready",
        message: "Your website has been created successfully.",
      });
      return result;
    } catch (error) {
      task.fail({
        title: "Website generation failed",
        message: error.message || "Please try again.",
      });
      throw error; // Keep existing page-level error handling if present.
    }
  };

  return <button onClick={generateWebsite}>Generate website</button>;
}
```

Adjust the import path according to the page's folder depth.

## 3. Update the message during a long operation

```jsx
const task = processing.start({
  title: "Creating your website",
  message: "Preparing your business information.",
});

try {
  const result = await websiteApi.generate();
  task.update({
    title: "Finishing your website",
    message: "Applying the final design details.",
  });
  task.complete({ title: "Website created", message: "Your website is ready." });
} catch (error) {
  task.fail({ title: "Generation failed", message: error.message });
}
```

Only send real stages from the backend or from known frontend milestones. Do not invent percentage completion.

## 4. Convenience wrapper

```jsx
const result = await processing.run(
  {
    title: "Designing your QR poster",
    message: "Creating a print-ready design for your business.",
    success: { title: "Poster ready", message: "Your poster is ready to download." },
  },
  () => qrApi.generateAnimatedDesign(qrId, orientation)
);
```

`run()` automatically marks success or failure and rethrows errors so existing page error handling continues to work.

## Behaviour

- Waits 400 ms before showing the overlay to avoid flashing on fast requests.
- Shows a simple animated illustration and indeterminate progress line.
- Shows a short completion state after an operation that was visibly processing.
- Supports a short error state; page-level error handling remains responsible for recovery.
- Respects `prefers-reduced-motion`.
- Has no extra npm dependencies.
- Does not fabricate progress percentages.

## Important limitations / next phase

This is the **frontend global processing layer**, not a background job queue.
A synchronous FastAPI request still occupies its request lifecycle until it finishes.
For long-running AI tasks (e.g. website generation, video processing), implement a separate
backend job system (Redis + Celery/RQ/Dramatiq, persistent job records, status endpoint and SSE).
Then call `task.update()` from genuine job status events. The frontend overlay can remain
unchanged when the backend job architecture is introduced.

Always call `complete`, `fail`, or `dismiss` for every started task. Do not start the task
before validation that can be completed locally.
