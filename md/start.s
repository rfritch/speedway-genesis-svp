	.section .text.boot
	.long	0x00FFFF00, _start
	.rept	26
	.long	_bad
	.endr
	.long	hblank				/* level 4 */
	.long	_bad
	.long	_ignore				/* level 6: vertical blank, not used */
	.rept	33
	.long	_bad
	.endr
	.ascii	"SEGA GENESIS    "
	.ascii	"HOMEBREW2026.12 "
	/* Emulators switch their SVP on when they see exactly this title at 0x150; ours is the one above */
	.ascii	"SPEEDWAY SVP                                    "
	.ascii	"Virtua Racing                                   "
	.ascii	"GM 00000000-00"
	.word	0
	.ascii	"J               "
	.long	0, 0x001FFFFF, 0x00FF0000, 0x00FFFFFF
	.ascii	"            "
	.ascii	"            "
	/* 0x1C8: the SVP's own boot program starts the cartridge only with "SV" here; then flags, unused, start address (word) */
	.ascii	"SV"
	.word	0, 0, 0x0400
	.ascii	"                                "
	.ascii	"JUE             "

	.section .text
_bad:	bra.s	_bad
_ignore:	rte

	.global _start
_start:
	move.w	#0x2700,%sr
	move.b	0xA10001,%d0
	andi.b	#0x0F,%d0
	beq.s	1f
	move.l	#0x53454741,0xA14000
1:	tst.w	0xC00004
	move.w	#0x8104,0xC00004
	move.w	#0x8F02,0xC00004
	moveq	#0,%d0
	move.l	#0x40000000,0xC00004
	move.w	#0x3FFF,%d1
2:	move.l	%d0,0xC00000
	dbf	%d1,2b
	move.l	#0x40000010,0xC00004
	moveq	#19,%d1
3:	move.l	%d0,0xC00000
	dbf	%d1,3b
	move.b	#0x9F,0xC00011
	move.b	#0xBF,0xC00011
	move.b	#0xDF,0xC00011
	move.b	#0xFF,0xC00011
	move.w	#0x0100,0xA11100		/* the Z80 stays off its bus until snd_init() */
	move.w	#0x0100,0xA11200
	move.b	#0x40,0xA10009
	lea	0x00FF0000,%a0
	move.w	#0x3FBF,%d1
4:	move.l	%d0,(%a0)+
	dbf	%d1,4b
	lea	__data_rom,%a0
	lea	__data_start,%a1
	move.w	#__data_words,%d1
	beq.s	6f
	subq.w	#1,%d1
5:	move.w	(%a0)+,(%a1)+
	dbf	%d1,5b
6:	jsr	main
	bra.w	_bad
