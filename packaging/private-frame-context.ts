// Pinned OMP context hook for an authorised inspection request. Register no tools.
export default function (pi) {
    pi.on("context", (event, ctx) => {
        const model = ctx.model;
        const permitted = model && model.provider + "/" + model.id === process.env.CENTAUR_INSPECTION_MODEL
            && model.input?.includes("image");
        const last = event.messages.length - 1;
        return {
            messages: event.messages.map((message, index) => {
                if (message.role !== "toolResult" || message.toolName !== "see_app"
                    || (permitted && index === last)) return message;
                return {
                    ...message,
                    content: message.content.filter(part => part.type !== "image"),
                };
            }),
        };
    });
}
