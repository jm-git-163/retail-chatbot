package com.moa.retail.chat.web.dto;

import io.swagger.v3.oas.annotations.media.Schema;

/** chat.yaml components.schemas.UserType */
@Schema(name = "UserType", enumAsRef = true)
public enum UserType {

	customer, marketer

}
