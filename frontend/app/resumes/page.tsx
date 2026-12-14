// Resume Library page: list resumes, upload PDF/DOCX, set default, rename, edit text, re-analyze, delete.
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  DeleteResumeModal,
  EditResumeTextModal,
  RenameResumeModal,
  UploadResumeModal,
} from "@/components/resume-modals";
import { Alert, Badge, Button, Card } from "@/components/ui";
import {
  analyzeResume,
  listResumes,
  updateResume,
  type ResumeListItem,
} from "@/lib/api";

export default function ResumesPage() {
  const queryClient = useQueryClient();
  const [uploadOpen, setUploadOpen] = useState(false);
  const [renameTarget, setRenameTarget] = useState<ResumeListItem | null>(null);
  const [editTextTarget, setEditTextTarget] = useState<ResumeListItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ResumeListItem | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [analyzingId, setAnalyzingId] = useState<string | null>(null);

  const {
    data: resumes,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["resumes"],
    queryFn: listResumes,
  });

  const refreshResumes = () => {
    void queryClient.invalidateQueries({ queryKey: ["resumes"] });
  };

  const setDefaultMutation = useMutation({
    mutationFn: (id: string) => updateResume(id, { is_default: true }),
    onSuccess: () => {
      setActionError(null);
      refreshResumes();
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "Failed to set default resume.");
    },
  });

  const handleAnalyze = async (id: string) => {
    setActionError(null);
    setAnalyzingId(id);
    try {
      await analyzeResume(id);
      refreshResumes();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to analyze resume.");
    } finally {
      setAnalyzingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-slate-900">
            Resume Library
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Upload 2–5 tailored resumes. AI picks the strongest match for each recipient.
          </p>
        </div>
        <Button className="w-full sm:w-auto" onClick={() => setUploadOpen(true)}>
          Upload resume
        </Button>
      </div>

      {actionError && <Alert tone="error">{actionError}</Alert>}

      {isLoading && (
        <div className="grid gap-4 sm:grid-cols-2">
          {[1, 2].map((item) => (
            <Card key={item} className="animate-pulse p-5">
              <div className="h-5 w-32 rounded bg-slate-200" />
              <div className="mt-2 h-4 w-48 rounded bg-slate-100" />
              <div className="mt-4 h-14 rounded bg-slate-100" />
            </Card>
          ))}
        </div>
      )}

      {isError && (
        <Alert tone="error" title="Could not load resumes">
          <p>{error instanceof Error ? error.message : "Unknown backend error."}</p>
          <Button variant="secondary" size="sm" className="mt-3" onClick={() => refetch()}>
            Retry
          </Button>
        </Alert>
      )}

      {!isLoading && !isError && resumes && resumes.length === 0 && (
        <Card className="p-10 text-center">
          <h2 className="text-base font-semibold text-slate-900">No resumes uploaded yet</h2>
          <p className="mt-1 text-sm text-slate-600">
            Upload your first PDF or DOCX resume to start creating personalized outreach runs.
          </p>
          <Button className="mt-4" onClick={() => setUploadOpen(true)}>
            Upload first resume
          </Button>
        </Card>
      )}

      {!isLoading && !isError && resumes && resumes.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2">
          {resumes.map((resume) => {
            const isAnalyzing = analyzingId === resume.id;
            return (
              <Card key={resume.id} className="flex flex-col justify-between p-5">
                <div className="space-y-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="text-base font-semibold text-slate-900">{resume.label}</h2>
                        {resume.is_default && <Badge tone="success">Default</Badge>}
                      </div>
                      <p className="mt-0.5 text-xs text-slate-500">
                        {resume.filename}
                        {resume.candidate_name ? ` · ${resume.candidate_name}` : ""}
                      </p>
                    </div>
                  </div>

                  <div className="text-sm text-slate-700">
                    {resume.summary ? (
                      <p>{resume.summary}</p>
                    ) : (
                      <p className="italic text-slate-500">
                        analyzing... (or click Re-analyze to run manually)
                      </p>
                    )}
                  </div>

                  {resume.skills && resume.skills.length > 0 && (
                    <div className="flex flex-wrap gap-1.5" aria-label="Extracted skills">
                      {resume.skills.map((skill) => (
                        <Badge key={skill} tone="neutral">
                          {skill}
                        </Badge>
                      ))}
                    </div>
                  )}

                  {resume.domains && resume.domains.length > 0 && (
                    <div className="flex flex-wrap gap-1.5" aria-label="Extracted domains">
                      {resume.domains.map((domain) => (
                        <Badge key={domain} tone="info">
                          {domain}
                        </Badge>
                      ))}
                    </div>
                  )}
                </div>

                <div className="mt-5 grid grid-cols-2 gap-2 border-t border-slate-100 pt-3 sm:flex sm:flex-wrap sm:items-center">
                  {!resume.is_default && (
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={setDefaultMutation.isPending}
                      onClick={() => setDefaultMutation.mutate(resume.id)}
                    >
                      Set default
                    </Button>
                  )}
                  <Button variant="secondary" size="sm" onClick={() => setRenameTarget(resume)}>
                    Rename
                  </Button>
                  <Button variant="secondary" size="sm" onClick={() => setEditTextTarget(resume)}>
                    Edit text
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={isAnalyzing}
                    onClick={() => handleAnalyze(resume.id)}
                  >
                    {isAnalyzing ? "Analyzing..." : "Re-analyze"}
                  </Button>
                  <Button
                    variant="danger"
                    size="sm"
                    className="col-span-2 sm:col-span-1 sm:ml-auto"
                    onClick={() => setDeleteTarget(resume)}
                  >
                    Delete
                  </Button>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      <UploadResumeModal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        onSuccess={refreshResumes}
      />
      <RenameResumeModal
        resume={renameTarget}
        onClose={() => setRenameTarget(null)}
        onSuccess={refreshResumes}
      />
      <EditResumeTextModal
        resume={editTextTarget}
        onClose={() => setEditTextTarget(null)}
        onSuccess={refreshResumes}
      />
      <DeleteResumeModal
        resume={deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onSuccess={refreshResumes}
      />
    </div>
  );
}
