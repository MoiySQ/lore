// Installed into the generated desktop reader after its navigation callbacks are defined.
const desktopReader = __STUDYMATE_READER__;
const desktopPracticeEnabled = useRef(false);
useEffect(() => {
  const origin = window.location.origin;
  if (window.parent === window || origin === "null") return;
  function openPractice(event) {
    if (document.documentElement.dataset.desktopReader === "missing-lab" && event.target instanceof Element &&
        event.target.closest('.smb-doc a[href^="../lab/"]')) {
      event.preventDefault();
      event.stopPropagation();
      return;
    }
    if (!desktopPracticeEnabled.current || view !== "lesson" || slug !== desktopReader.course || !nodeId) return;
    const marker = event.target instanceof Element && event.target.closest('[data-proto="quiz-marker"][data-state="resolved"]');
    const anchor = marker?.getAttribute?.("data-practice-anchor");
    if (!anchor) return;
    event.preventDefault();
    event.stopPropagation();
    window.parent.postMessage({...desktopReader, type: "studymate:reader-practice", node: nodeId, anchor}, origin);
  }
  function receive(event) {
    const request = event.data;
    if (event.source !== window.parent || event.origin !== origin ||
        request?.type !== "studymate:reader-open" || request.course !== desktopReader.course ||
        request.version !== desktopReader.version || typeof request.node !== "string") return;
    desktopPracticeEnabled.current = request.practice === true;
    document.documentElement.toggleAttribute("data-desktop-practice", desktopPracticeEnabled.current);
    document.documentElement.dataset.desktopReader = request.missingLab === true ? "missing-lab" : "reading";
    const course = subjects.find(item => item.slug === desktopReader.course);
    const target = course?.nodes.find(item => item.id === request.node && item.lesson_md);
    if (target && (view !== "lesson" || slug !== course.slug || nodeId !== target.id)) goLesson(course, target.id);
    else if (target) {
      window.parent.postMessage({...desktopReader, type: "studymate:reader-position", node: target.id}, origin);
    }
  }
  window.addEventListener("message", receive);
  document.addEventListener("click", openPractice, true);
  return () => {
    window.removeEventListener("message", receive);
    document.removeEventListener("click", openPractice, true);
  };
}, [subjects, view, slug, nodeId]);

useEffect(() => {
  if (window.parent === window || window.location.origin === "null") return;
  window.parent.postMessage({
    ...desktopReader, type: "studymate:reader-position",
    node: view === "lesson" && slug === desktopReader.course && node?.lesson_md ? nodeId : null,
  }, window.location.origin);
}, [view, slug, nodeId, node]);
