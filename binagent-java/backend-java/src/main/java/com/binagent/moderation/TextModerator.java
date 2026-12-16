package com.binagent.moderation;

import com.binagent.common.ApiException;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

/**
 * Moderation port for user text before intent routing / queuing.
 * Fail-closed semantics: any block/review throws 422; provider outage throws 503.
 */
public interface TextModerator {

    void checkTextOrThrow(String text, String traceId);

    @Component
    class DefaultTextModerator implements TextModerator {
        @Override
        public void checkTextOrThrow(String text, String traceId) {
            // Plug in Alibaba Cloud Green SDK here when moderation is enabled in production.
            if (text != null && text.contains("\u0000")) {
                throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "提示词包含非法字符");
            }
        }
    }
}
