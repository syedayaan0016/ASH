"""Natural-language requests -> executable MCP plans.

The planner is deterministic and offline: it recognises intent with
capability keywords, then builds a dependency-aware plan. It never invents a
tool: a capability with no discovered tool becomes a reported blocker. Users
never have to name an MCP server or tool.
"""
from __future__ import annotations

from mcp_hub.orchestrator import ExecutionPlan, Step
from mcp_hub.router import CapabilityRouter


def _step(step_id: str, capability: str, description: str, *,
          arguments=None, depends_on=(), optional=False) -> Step:
    return Step(
        id=step_id, capability=capability, description=description,
        arguments=dict(arguments or {}), depends_on=tuple(depends_on),
        optional=optional,
    )


class NaturalLanguagePlanner:
    def __init__(self, router: CapabilityRouter):
        self.router = router

    # -- intent ----------------------------------------------------------
    @staticmethod
    def classify(request: str) -> str:
        text = request.lower()
        if any(word in text for word in ("video", "reel", "short", "animation", "clip")):
            return "video"
        if any(word in text for word in ("android", "apk", "kotlin", "flutter", "mobile app")):
            return "android"
        if any(word in text for word in ("3d", "blender", "mesh", "vehicle model")):
            return "3d"
        if any(word in text for word in ("instagram", "youtube", "facebook", "meta",
                                          "content calendar", "social media")):
            return "social"
        if any(word in text for word in ("research", "find out", "compare", "look up",
                                          "collect information")):
            return "research"
        if any(word in text for word in ("note", "todo", "to-do", "remind me to write")):
            return "notes"
        return "general"

    # -- recipes ---------------------------------------------------------
    def _video_plan(self, request: str) -> list:
        return [
            _step("visuals", "image-generation",
                  "Generate the key visuals for the video",
                  arguments={"prompt": request}),
            _step("clips", "video-generation",
                  "Animate the visuals into short clips",
                  arguments={"prompt": request}, depends_on=("visuals",), optional=True),
            _step("edit", "video-editing",
                  "Combine and polish the clips into the final cut",
                  depends_on=("clips",), optional=True),
        ]

    def _android_plan(self, request: str) -> list:
        return [
            _step("build", "android-build",
                  "Create and build the Android app",
                  arguments={"request": request}),
        ]

    def _3d_plan(self, request: str) -> list:
        return [
            _step("model", "3d-asset", "Create the 3D asset",
                  arguments={"prompt": request}),
        ]

    def _social_plan(self, request: str) -> list:
        return [
            _step("packaging", "youtube-seo",
                  "Write titles, descriptions, tags and a thumbnail brief",
                  arguments={"request": request}, optional=True),
            _step("thumbnail", "image-generation",
                  "Generate the thumbnail",
                  arguments={"prompt": request}, depends_on=("packaging",), optional=True),
            _step("publish", "youtube-publish",
                  "Upload and publish (requires explicit approval)",
                  depends_on=("thumbnail",), optional=True),
        ]

    def _research_plan(self, request: str) -> list:
        return [
            _step("research", "web-research", "Research the request",
                  arguments={"query": request}),
        ]

    def _notes_plan(self, request: str) -> list:
        return [
            _step("capture", "notes", "Save the request as a note",
                  arguments={"title": request[:80], "text": request}),
        ]

    def _general_plan(self, request: str) -> list:
        matches = [match for match in self.router.match(request) if match.available][:3]
        return [
            _step(f"step{i + 1}", match.capability.id,
                  f"{match.capability.label}: {request[:120]}",
                  arguments={"request": request},
                  depends_on=(f"step{i}",) if i else ())
            for i, match in enumerate(matches)
        ]

    # -- assembly --------------------------------------------------------
    def plan(self, request: str) -> ExecutionPlan:
        if not isinstance(request, str) or len(request.strip()) < 3:
            raise ValueError("the request is too short")
        request = request.strip()[:2000]
        intent = self.classify(request)
        builders = {
            "video": self._video_plan,
            "android": self._android_plan,
            "3d": self._3d_plan,
            "social": self._social_plan,
            "research": self._research_plan,
            "notes": self._notes_plan,
            "general": self._general_plan,
        }
        steps = builders[intent](request)
        studio = {
            "video": "creative", "android": "development", "3d": "creative",
            "social": "social", "research": "automation", "notes": "automation",
        }.get(intent, "automation")
        missing = []
        notes = []
        if not steps:
            missing.append("no-matching-capability")
            notes.append(
                "No installed capability matches this request yet. Connect an "
                "MCP server for it, then plan again."
            )
        for step in steps:
            match = next((item for item in self.router.capabilities
                          if item.id == step.capability), None)
            tools = self.router.tools_for(match) if match else []
            if not tools:
                missing.append(step.capability)
        if missing:
            notes.append(
                "Some capabilities are not installed or enabled right now: "
                + ", ".join(sorted(set(missing)))
                + ". Connect the matching MCP server, then plan again."
            )
        notes.append("Nothing runs until you approve the plan.")
        plan = ExecutionPlan(request=request, steps=steps, studio=studio,
                             notes=notes, missing=sorted(set(missing)))
        try:
            plan.validate()
        except ValueError as error:
            notes.append(f"Plan needs attention: {error}")
        return plan
