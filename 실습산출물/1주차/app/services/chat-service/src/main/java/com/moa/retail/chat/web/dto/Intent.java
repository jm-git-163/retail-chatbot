package com.moa.retail.chat.web.dto;

import io.swagger.v3.oas.annotations.media.Schema;

/** chat.yaml components.schemas.Intent */
@Schema(name = "Intent", enumAsRef = true)
public enum Intent {

	S1, S2, S3, S4, out_of_scope;

	/** 문자열을 Intent 로 바꾼다. 계약 밖 값이면 null. */
	public static Intent parse(String value) {
		if (value == null) {
			return null;
		}
		for (Intent intent : values()) {
			if (intent.name().equals(value)) {
				return intent;
			}
		}
		return null;
	}

}
