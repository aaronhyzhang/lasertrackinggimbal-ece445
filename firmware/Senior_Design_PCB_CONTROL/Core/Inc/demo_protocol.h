#ifndef DEMO_PROTOCOL_H
#define DEMO_PROTOCOL_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
typedef enum { NET_POSITION, NET_HEARTBEAT, NET_STATUS, NET_DISABLE, NET_CALIBRATE, NET_ZERO,
    NET_CONFIG,NET_SET,NET_TEST,NET_TESTINFO,NET_TRACE,NET_DIAG,NET_HEALTH,NET_MOTION,NET_ARM } net_operation_t;
typedef struct { net_operation_t operation; uint32_t session, sequence, millidegrees,args[6]; } net_command_t;
bool protocol_u32(const char *s,uint32_t *out);
/* Strict ASCII: G1 session sequence POSITION mdeg|HEARTBEAT|STATUS|DISABLE|CALIBRATE */
bool protocol_parse(const void *bytes,size_t length,net_command_t *out);
bool protocol_newer(uint32_t value,uint32_t previous);
#endif
