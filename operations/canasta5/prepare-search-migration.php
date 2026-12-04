<?php
// Run once, as root, through maintenance/run.php eval in the private updater.
// Only its disposable SQL patch changes. Production web image files are untouched.
if ( MW_VERSION !== '1.47.0' || !in_array( $GLOBALS['wgDBserver'], [ 'db', 'db-canasta5' ], true ) ) {
    throw new RuntimeException( 'Unexpected runtime or database for the private migration' );
}
if ( $GLOBALS['wgDBserver'] === 'db' && $GLOBALS['wgServer'] !== 'https://localhost:4296' ) {
    throw new RuntimeException( 'The db alias is only allowed in the isolated rehearsal' );
}
$path = $GLOBALS['IP'] . '/sql/mysql/patch-searchindex-pk-titlelength.sql';
$original = file_get_contents( $path );
if ( hash( 'sha256', $original ) !== 'efe3726fb29f3c0cb3c2fcace31ff5759c7488fb97d3b9028f2b622abd8cbe0a' ) {
    throw new RuntimeException( 'Native search migration differs from the reviewed RC2 patch' );
}
$db = \MediaWiki\MediaWikiServices::getInstance()->getConnectionProvider()->getPrimaryDatabase();
$primary = $db->indexExists( 'searchindex', 'PRIMARY', __METHOD__ );
$oldIndex = $db->indexExists( 'searchindex', 'si_page', __METHOD__ );
if ( !$primary ) {
    $drop = $oldIndex ? 'DROP INDEX si_page,' : '';
    $replacement = "ALTER TABLE /*_*/searchindex\n  $drop\n  CHANGE si_title si_title MEDIUMTEXT NOT NULL,\n  ADD PRIMARY KEY (si_page);\n";
    // Both operations keep their native definitions, in a single table rebuild.
    // MariaDB leaves the original table in place if this DDL is interrupted.
    // The native updater owns its completion marker and recognizes the PRIMARY
    // index on restart, including recovery from the old two-statement migration.
    if ( file_put_contents( $path, $replacement ) !== strlen( $replacement ) ) {
        throw new RuntimeException( 'Could not prepare the disposable migration patch' );
    }
}
echo json_encode( [ 'native_patch_sha256' => hash( 'sha256', $original ),
    'combined_search_migration' => !$primary, 'old_index_present' => $oldIndex,
    'native_completion_markers_preserved' => true ] ) . "\n";
