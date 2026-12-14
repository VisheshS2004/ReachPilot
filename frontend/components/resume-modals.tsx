// Accessible modals for uploading, renaming, editing extracted text, and deleting resumes.
"use client";

import { useQuery } from "@tanstack/react-query";
import { useRef, useState, type DragEvent, type FormEvent } from "react";
import { z } from "zod";

import { Alert, Button, Modal } from "@/components/ui";
import {
  deleteResume,
  getResume,
  updateResume,
  uploadResume,
  type ResumeListItem,
} from "@/lib/api";

const labelSchema = z
  .string()
  .trim()
  .min(1, "Label is required.")
  .max(100, "Label must be 100 characters or fewer.");

function isAllowedResumeFile(file: File): boolean {
  const lower = file.name.toLowerCase();
  return lower.endsWith(".pdf") || lower.endsWith(".docx");
}

function UploadResumeForm({
  onClose,
  onSuccess,
}: {
  onClose: () => void;
  onSuccess: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [label, setLabel] = useState("");
  const [dragActive, setDragActive] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const handleFileSelect = (picked: File | null) => {
    if (!picked) return;
    if (!isAllowedResumeFile(picked)) {
      setError("Only PDF (.pdf) and Word (.docx) files are supported.");
      return;
    }
    setError(null);
    setFile(picked);
    if (!label.trim()) {
      const base = picked.name.replace(/\.(pdf|docx)$/i, "").replace(/[_-]+/g, " ").trim();
      if (base) {
        setLabel(base.slice(0, 100));
      }
    }
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragActive(false);
    const dropped = event.dataTransfer.files?.[0] ?? null;
    handleFileSelect(dropped);
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const parsedLabel = labelSchema.safeParse(label);
    if (!parsedLabel.success) {
      setError(parsedLabel.error.issues[0]?.message ?? "Invalid label.");
      return;
    }
    if (!file) {
      setError("Choose a PDF or DOCX resume file to upload.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      await uploadResume(file, parsedLabel.data);
      onSuccess();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload resume.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      {error && <Alert tone="error">{error}</Alert>}

      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={handleDrop}
        className={`rounded-xl border-2 border-dashed p-6 text-center transition-colors ${
          dragActive
            ? "border-slate-900 bg-slate-100"
            : "border-slate-300 bg-slate-50 hover:border-slate-400"
        }`}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          className="sr-only"
          aria-label="Choose PDF or DOCX resume file"
          onChange={(e) => handleFileSelect(e.target.files?.[0] ?? null)}
        />
        <p className="text-sm font-medium text-slate-800">
          {file ? `Selected: ${file.name}` : "Drag and drop a PDF or DOCX resume here"}
        </p>
        <p className="mt-1 text-xs text-slate-500">
          Text-based PDF or DOCX only (scanned PDFs are rejected)
        </p>
        <Button
          variant="secondary"
          size="sm"
          className="mt-3"
          onClick={() => fileInputRef.current?.click()}
        >
          Browse file
        </Button>
      </div>

      <div>
        <label htmlFor="upload-resume-label" className="block text-sm font-medium text-slate-800">
          Label
        </label>
        <input
          id="upload-resume-label"
          type="text"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          placeholder="e.g. Backend Infrastructure"
          className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 sm:text-sm"
          required
        />
        <p className="mt-1 text-xs text-slate-500">
          Used by AI to distinguish between your resumes (unique per account).
        </p>
      </div>

      <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
        <Button
          variant="secondary"
          className="w-full sm:w-auto"
          onClick={onClose}
          disabled={submitting}
        >
          Cancel
        </Button>
        <Button type="submit" className="w-full sm:w-auto" disabled={submitting}>
          {submitting ? "Uploading..." : "Upload resume"}
        </Button>
      </div>
    </form>
  );
}

export function UploadResumeModal({
  open,
  onClose,
  onSuccess,
}: {
  open: boolean;
  onClose: () => void;
  onSuccess: () => void;
}) {
  return (
    <Modal open={open} onClose={onClose} title="Upload resume">
      {open ? <UploadResumeForm onClose={onClose} onSuccess={onSuccess} /> : null}
    </Modal>
  );
}

function RenameResumeForm({
  resume,
  onClose,
  onSuccess,
}: {
  resume: ResumeListItem;
  onClose: () => void;
  onSuccess: () => void;
}) {
  const [label, setLabel] = useState(resume.label);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const parsed = labelSchema.safeParse(label);
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Invalid label.");
      return;
    }

    setSaving(true);
    setError(null);
    try {
      await updateResume(resume.id, { label: parsed.data });
      onSuccess();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to rename resume.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      {error && <Alert tone="error">{error}</Alert>}
      <div>
        <label htmlFor="rename-resume-label" className="block text-sm font-medium text-slate-800">
          Label
        </label>
        <input
          id="rename-resume-label"
          type="text"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 sm:text-sm"
          required
        />
      </div>
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          variant="secondary"
          className="w-full sm:w-auto"
          onClick={onClose}
          disabled={saving}
        >
          Cancel
        </Button>
        <Button type="submit" className="w-full sm:w-auto" disabled={saving}>
          {saving ? "Saving..." : "Save label"}
        </Button>
      </div>
    </form>
  );
}

export function RenameResumeModal({
  resume,
  onClose,
  onSuccess,
}: {
  resume: ResumeListItem | null;
  onClose: () => void;
  onSuccess: () => void;
}) {
  return (
    <Modal open={resume !== null} onClose={onClose} title="Rename resume">
      {resume ? (
        <RenameResumeForm
          key={resume.id}
          resume={resume}
          onClose={onClose}
          onSuccess={onSuccess}
        />
      ) : null}
    </Modal>
  );
}

function EditResumeTextEditor({
  resumeId,
  initialText,
  onClose,
  onSuccess,
}: {
  resumeId: string;
  initialText: string;
  onClose: () => void;
  onSuccess: () => void;
}) {
  const [rawText, setRawText] = useState(initialText);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!rawText.trim()) {
      setError("Extracted text cannot be empty.");
      return;
    }

    setSaving(true);
    setError(null);
    try {
      await updateResume(resumeId, { raw_text: rawText.trim() });
      onSuccess();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update extracted text.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      {error && <Alert tone="error">{error}</Alert>}
      <div>
        <label
          htmlFor="edit-resume-raw-text"
          className="block text-sm font-medium text-slate-800"
        >
          Extracted resume text
        </label>
        <textarea
          id="edit-resume-raw-text"
          rows={10}
          value={rawText}
          onChange={(e) => setRawText(e.target.value)}
          className="mt-1 w-full rounded-lg border border-slate-300 bg-white p-3 font-mono text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 sm:text-xs"
        />
        <p className="mt-1 text-xs text-slate-500">
          Saving re-runs background resume analysis when text changes.
        </p>
      </div>
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          variant="secondary"
          className="w-full sm:w-auto"
          onClick={onClose}
          disabled={saving}
        >
          Cancel
        </Button>
        <Button type="submit" className="w-full sm:w-auto" disabled={saving}>
          {saving ? "Saving..." : "Save changes"}
        </Button>
      </div>
    </form>
  );
}

function EditResumeTextLoader({
  resume,
  onClose,
  onSuccess,
}: {
  resume: ResumeListItem;
  onClose: () => void;
  onSuccess: () => void;
}) {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["resume-detail", resume.id],
    queryFn: () => getResume(resume.id),
  });

  if (isLoading) {
    return <div className="py-10 text-center text-sm text-slate-500">Loading resume text...</div>;
  }

  if (isError || !data) {
    return (
      <div className="space-y-4">
        <Alert tone="error">
          {error instanceof Error ? error.message : "Failed to load extracted text."}
        </Alert>
        <div className="flex justify-end">
          <Button variant="secondary" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>
    );
  }

  return (
    <EditResumeTextEditor
      key={data.updated_at}
      resumeId={resume.id}
      initialText={data.raw_text}
      onClose={onClose}
      onSuccess={onSuccess}
    />
  );
}

export function EditResumeTextModal({
  resume,
  onClose,
  onSuccess,
}: {
  resume: ResumeListItem | null;
  onClose: () => void;
  onSuccess: () => void;
}) {
  return (
    <Modal
      open={resume !== null}
      onClose={onClose}
      title={resume ? `Edit extracted text — ${resume.label}` : "Edit extracted text"}
      maxWidthClass="max-w-2xl"
    >
      {resume ? (
        <EditResumeTextLoader
          key={resume.id}
          resume={resume}
          onClose={onClose}
          onSuccess={onSuccess}
        />
      ) : null}
    </Modal>
  );
}

function DeleteResumeConfirm({
  resume,
  onClose,
  onSuccess,
}: {
  resume: ResumeListItem;
  onClose: () => void;
  onSuccess: () => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleConfirm = async () => {
    setDeleting(true);
    setError(null);
    try {
      await deleteResume(resume.id);
      onSuccess();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete resume.");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="space-y-4">
      {error && <Alert tone="error">{error}</Alert>}
      <p className="text-sm text-slate-700">
        Are you sure you want to delete{" "}
        <span className="font-semibold text-slate-900">{resume.label}</span> ({resume.filename})?
        This removes both the database record and stored file.
      </p>
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          variant="secondary"
          className="w-full sm:w-auto"
          onClick={onClose}
          disabled={deleting}
        >
          Cancel
        </Button>
        <Button
          variant="danger"
          className="w-full sm:w-auto"
          onClick={handleConfirm}
          disabled={deleting}
        >
          {deleting ? "Deleting..." : "Delete resume"}
        </Button>
      </div>
    </div>
  );
}

export function DeleteResumeModal({
  resume,
  onClose,
  onSuccess,
}: {
  resume: ResumeListItem | null;
  onClose: () => void;
  onSuccess: () => void;
}) {
  return (
    <Modal open={resume !== null} onClose={onClose} title="Delete resume">
      {resume ? (
        <DeleteResumeConfirm
          key={resume.id}
          resume={resume}
          onClose={onClose}
          onSuccess={onSuccess}
        />
      ) : null}
    </Modal>
  );
}
