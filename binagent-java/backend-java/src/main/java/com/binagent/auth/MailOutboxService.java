package com.binagent.auth;

import com.binagent.common.ApiException;
import com.binagent.config.BinAgentProperties;
import lombok.RequiredArgsConstructor;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.http.HttpStatus;
import org.springframework.mail.SimpleMailMessage;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;

@Service
@RequiredArgsConstructor
public class MailOutboxService {

    private final BinAgentProperties properties;
    private final ObjectProvider<JavaMailSender> mailSenderProvider;

    public void sendCode(String toEmail, String subject, String body) {
        if ("smtp".equalsIgnoreCase(properties.getMailMode())) {
            JavaMailSender sender = mailSenderProvider.getIfAvailable();
            if (sender == null) {
                throw new ApiException(HttpStatus.SERVICE_UNAVAILABLE, "邮件暂时无法发送，请稍后重试");
            }
            try {
                SimpleMailMessage msg = new SimpleMailMessage();
                msg.setTo(toEmail);
                msg.setSubject(subject);
                msg.setText(body);
                sender.send(msg);
                return;
            } catch (Exception e) {
                throw new ApiException(HttpStatus.SERVICE_UNAVAILABLE, "邮件暂时无法发送，请稍后重试");
            }
        }
        try {
            Path dir = Path.of(properties.getOutboxDir());
            Files.createDirectories(dir);
            String filename = Instant.now().toEpochMilli() + "-" + toEmail.replace("@", "_at_") + ".txt";
            Files.writeString(dir.resolve(filename), "To: " + toEmail + "\nSubject: " + subject + "\n\n" + body);
        } catch (IOException e) {
            throw new ApiException(HttpStatus.SERVICE_UNAVAILABLE, "邮件暂时无法发送，请稍后重试");
        }
    }
}
