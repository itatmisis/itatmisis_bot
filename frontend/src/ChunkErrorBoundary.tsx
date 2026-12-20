import { Component, type ErrorInfo, type ReactNode } from "react";
import { api } from "./api";
import { EmptyState } from "./ui";

export function isChunkLoadError(error: unknown): boolean {
  if (!(error instanceof Error)) return false;
  if (error.name === "ChunkLoadError") return true;
  return /failed to fetch dynamically imported module|importing a module script failed|error loading dynamically imported module|unable to preload css|loading chunk|^load failed$/i.test(
    error.message,
  );
}

export function safeTelemetryCode(value: string): string {
  const normalized = value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_.:-]+/g, "_")
    .replace(/^[^a-z0-9]+/, "")
    .slice(0, 64);
  return normalized || "unknown";
}

interface ChunkErrorBoundaryProps {
  section: string;
  title?: string;
  onClose?: () => void;
  closeLabel?: string;
  onError?: (error: Error, info: ErrorInfo) => void;
  children: ReactNode;
}

interface ChunkErrorBoundaryState {
  error?: Error;
}

export class ChunkErrorBoundary extends Component<
  ChunkErrorBoundaryProps,
  ChunkErrorBoundaryState
> {
  state: ChunkErrorBoundaryState = {};

  static getDerivedStateFromError(error: Error): ChunkErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error(
      `Chunk boundary failed (${this.props.section})`,
      error,
      info.componentStack,
    );
    const safeSection = safeTelemetryCode(this.props.section);
    const reasonCode = isChunkLoadError(error)
      ? "chunk_load_failed"
      : "render_error";
    void api.track("admin_error", "lazy_chunk", safeSection, {
      properties: {
        section: safeSection,
        reason_code: reasonCode,
      },
    });
    this.props.onError?.(error, info);
  }

  private handleRetry = (): void => {
    if (isChunkLoadError(this.state.error)) {
      window.location.reload();
      return;
    }
    this.setState({ error: undefined });
  };

  render(): ReactNode {
    if (this.state.error) {
      const chunkError = isChunkLoadError(this.state.error);
      const retryButton = (
        <button
          className="secondary secondary--fit"
          type="button"
          onClick={this.handleRetry}
        >
          Повторить загрузку
        </button>
      );
      const action = this.props.onClose ? (
        <div
          style={{
            marginTop: 16,
            display: "flex",
            gap: 8,
            flexWrap: "wrap",
            justifyContent: "center",
          }}
        >
          {retryButton}
          <button
            className="ghost-button"
            type="button"
            onClick={this.props.onClose}
          >
            {this.props.closeLabel || "Назад"}
          </button>
        </div>
      ) : (
        retryButton
      );
      return (
        <div role="alert">
          <EmptyState
            icon="lock"
            title={this.props.title || "Не удалось загрузить раздел"}
            text={
              chunkError
                ? "Проверьте подключение к интернету и повторите загрузку."
                : "Произошла ошибка при отображении раздела. Попробуйте повторить загрузку."
            }
            action={action}
          />
        </div>
      );
    }
    return this.props.children;
  }
}
