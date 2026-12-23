export const TASK_LABEL: Record<string, string> = {
  multiple_choice: "Multiple choice",
  short_answer: "Short answer",
  math: "Math",
  classification: "Classification",
  generation: "Generation",
  multimodal_qa: "Multimodal QA",
  chat: "Chat",
};

export const MODALITY_LABEL: Record<string, string> = {
  text: "Text",
  image: "Image",
  audio: "Audio",
  video: "Video",
  document: "Document",
  multimodal: "Multimodal",
};

export const taskLabel = (t: string | null | undefined) => (t ? TASK_LABEL[t] ?? t : "—");
