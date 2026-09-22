import { Component } from "react";
import { HOME } from "../vocabulary.js";

/**
 * The screen a broken page falls back to.
 *
 * Split out from the boundary itself because there are two ways to arrive at
 * it now (#464): this class, which catches anything React throws below it, and
 * the router's own `errorElement`, which intercepts a route's render error
 * before it can reach any class boundary above the router. Both must land on
 * the same screen, or which of the two caught the error would be visible to
 * the person reading it.
 */
export function ErrorFallback({ message = null, onReset }) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-white dark:bg-gray-950 gap-4 px-6 text-center">
      <p className="text-2xl font-bold text-gray-900 dark:text-white">Something went wrong.</p>
      {message && (
        <p className="text-sm text-gray-500 max-w-md">{message}</p>
      )}
      <div className="flex gap-3 mt-2">
        <button
          onClick={onReset}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 transition"
        >
          Try again
        </button>
        <a
          href="/dashboard"
          className="rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
        >
          {HOME}
        </a>
      </div>
    </div>
  );
}

/**
 * Catches unhandled render errors and shows a friendly fallback UI.
 * Wrap around <App /> or individual page subtrees as needed.
 */
export default class ErrorBoundary extends Component {
  state = { hasError: false, message: null };

  static getDerivedStateFromError(error) {
    return { hasError: true, message: error?.message ?? null };
  }

  componentDidCatch(error, info) {
    console.error("[ErrorBoundary]", error, info);
  }

  handleReset = () => this.setState({ hasError: false, message: null });

  render() {
    if (!this.state.hasError) return this.props.children;

    return <ErrorFallback message={this.state.message} onReset={this.handleReset} />;
  }
}
