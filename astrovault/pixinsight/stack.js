#engine v8

/*
 * AstroVault: calibrates and registers the lights of one session and filter, and integrates selections of them.
 * PixInsight runs this file; astrovault/stacking.py writes the job. Usage: PixInsight ... -r=stack.js,<job.json>
 *
 * Source images are only read. Everything is written below the job's work folder.
 */
var job = JSON.parse( File.readTextFile( jsArguments[0] ) );
var state = { step: "", done: 0, total: 0, finished: false, error: null, result: {} };

function report( step, done, total )
{
   if ( step ) state.step = step;
   state.done = done || 0;
   state.total = total || 0;
   // Written under another name first, as AstroVault may read it at any moment.
   File.writeTextFile( job.status + ".tmp", JSON.stringify( state ) );
   if ( File.exists( job.status ) )
      File.remove( job.status );
   File.move( job.status + ".tmp", job.status );
}

function folder( name )
{
   var path = job.work + "/" + name;
   if ( !File.directoryExists( path ) )
      File.createDirectory( path, true );
   return path;
}

function enabled( files )
{
   return files.map( function( f ) { return [ true, f ]; } );
}

function run( process, what )
{
   if ( !process.executeGlobal() )
      throw new Error( what + " failed" );
   return process;
}

function saveIntegration( P, path )
{
   var names = [ P.lowRejectionMapImageId, P.highRejectionMapImageId, P.slopeMapImageId ];
   var window = ImageWindow.windowById( P.integrationImageId );
   if ( window.isNull )
      throw new Error( "The integration produced no image" );
   if ( File.exists( path ) )
      File.remove( path );
   var saved = window.saveAs( path, false, false, false, false );
   window.forceClose();
   for ( var i = 0; i < names.length; ++i )
      if ( names[i] )
      {
         var map = ImageWindow.windowById( names[i] );
         if ( !map.isNull )
            map.forceClose();
      }
   if ( !saved )
      throw new Error( "Unable to write " + path );
}

function integration( files )
{
   var P = new ImageIntegration;
   P.images = files.map( function( f ) { return [ true, f, "", "" ]; } );
   P.combination = ImageIntegration.Average;
   P.rejection = files.length <= 6 ? ImageIntegration.PercentileClip : ImageIntegration.WinsorizedSigmaClip;
   P.generateRejectionMaps = false;
   P.generateDrizzleData = false;
   P.evaluateSNR = false;
   P.showImages = true; // the result is a window that is saved and closed here
   P.noGUIMessages = true;
   P.useCache = false;
   return P;
}

/* A master is either a given file or made once from raw frames. */
function master( kind, spec, calibration )
{
   if ( !spec )
      return "";
   if ( spec.master )
      return spec.master;
   var path = folder( "masters" ) + "/" + spec.name + ".xisf";
   if ( File.exists( path ) )
      return path;
   var files = spec.files;
   if ( files.length < 3 )
      throw new Error( "At least three frames are needed for a master " + kind );
   if ( kind == "flat" && calibration )
      files = calibrate( files, folder( "flats" ), calibration, "", 0, "Calibrating flats" );
   report( "Combining " + files.length + " " + kind + " frames" );
   var P = integration( files );
   P.weightMode = ImageIntegration.DontCare;
   if ( kind == "flat" )
   {
      P.normalization = ImageIntegration.Multiplicative;
      P.rejectionNormalization = ImageIntegration.EqualizeFluxes;
   }
   else
   {
      P.normalization = ImageIntegration.NoNormalization;
      P.rejectionNormalization = ImageIntegration.NoRejectionNormalization;
   }
   run( P, "Combining the " + kind + " frames" );
   // An interrupted run must not leave half a master behind.
   saveIntegration( P, path + ".new.xisf" );
   File.move( path + ".new.xisf", path );
   return path;
}

function chunks( list, size )
{
   var result = [];
   for ( var i = 0; i < list.length; i += size )
      result.push( list.slice( i, i + size ) );
   return result;
}

function output( input, directory, postfix )
{
   return directory + "/" + File.extractName( input ) + postfix + ".xisf";
}

function calibrate( files, directory, dark, flat, pedestal, step )
{
   var done = 0, result = [];
   if ( step )
      report( step, 0, files.length );
   chunks( files, 8 ).forEach( function( part )
   {
      var P = new ImageCalibration;
      P.targetFrames = enabled( part );
      P.enableCFA = !!job.cfa;
      P.masterBiasEnabled = false;
      P.masterDarkEnabled = !!dark;
      P.masterDarkPath = dark || "";
      P.masterFlatEnabled = !!flat;
      P.masterFlatPath = flat || "";
      P.calibrateBias = P.calibrateDark = P.calibrateFlat = false;
      P.optimizeDarks = false; // the dark has the exposure of the lights and contains the bias
      P.evaluateNoise = P.evaluateSignal = false; // AstroVault supplies the weights
      P.cosmeticCorrectionHigh = flat !== "" || pedestal > 0;
      P.outputDirectory = directory;
      P.outputPostfix = "_c";
      P.outputPedestal = pedestal; // keeps a dark sky above zero
      P.outputPedestalMode = ImageCalibration.OutputPedestal_Literal;
      P.overwriteExistingFiles = true;
      P.noGUIMessages = true;
      run( P, "Calibration" );
      part.forEach( function( f ) { result.push( output( f, directory, "_c" ) ); } );
      done += part.length;
      if ( step )
         report( step, done, files.length );
   } );
   return result;
}

/* Brings the stars of every light to the same brightness. PixInsight's own scaling follows the sky, not the stars. */
function scale( path, factor )
{
   var window = ImageWindow.open( path )[0];
   window.mainView.beginProcess( UndoFlag.NoSwapFile );
   window.mainView.image.apply( factor, ImageOp.Mul );
   window.mainView.endProcess();
   var saved = window.saveAs( path, false, false, false, false );
   window.forceClose();
   if ( !saved )
      throw new Error( "Unable to write " + path );
}

function align( reference, files, directory, tolerant )
{
   var A = new StarAlignment;
   A.referenceImage = reference;
   A.referenceIsFile = true;
   A.targets = files.map( function( f ) { return [ true, true, f ]; } );
   A.outputDirectory = directory;
   A.outputPostfix = "_r";
   A.generateDrizzleData = false;
   A.overwriteExistingFiles = true;
   A.onError = StarAlignment.Continue;
   if ( tolerant )
   {
      A.structureLayers = 6;
      A.maxStarDistortion = 1; // 1 accepts any shape
      A.allowClusteredSources = true;
      A.sensitivity = 0.1;
      A.peakResponse = 0.9;
   }
   // It fails when no light of the group can be registered; the caller looks at the files.
   try { A.executeGlobal(); } catch ( error ) {}
}

function prepare()
{
   var spec = job.prepare, darks = folder( "calibrated" ), registered = folder( "registered" );
   var dark = master( "dark", spec.dark, "" );
   var flat = master( "flat", spec.flat, spec.flat && !spec.flat.master ? master( "flat dark", spec.flatDark, "" ) : "" );
   // The reference comes first; lights registered earlier are kept, so an interrupted run continues.
   var lights = spec.lights.filter( function( l ) { return !File.exists( registered + "/" + l.id + ".xisf" ); } );
   var reference = spec.lights[0], fixed = job.work + "/reference.xisf", done = spec.lights.length - lights.length, total = spec.lights.length;
   if ( !File.exists( fixed ) )
      lights = spec.lights.slice();
   var step = "Calibrating and registering lights", failed = [];
   report( step, done, total );
   chunks( lights, 6 ).forEach( function( part )
   {
      var files = calibrate( part.map( function( l ) { return l.file; } ), darks, dark, flat, 200, "" );
      if ( job.cfa )
      {
         var D = new Debayer;
         D.cfaPattern = Debayer[ job.cfa ];
         D.debayerMethod = Debayer.VNG;
         D.evaluateNoise = D.evaluateSignal = false;
         D.targetItems = enabled( files );
         D.outputDirectory = darks;
         D.outputPostfix = "_d";
         D.overwriteExistingFiles = true;
         D.noGUIMessages = true;
         run( D, "Debayering" );
         files.forEach( function( f ) { File.remove( f ); } );
         files = files.map( function( f ) { return output( f, darks, "_d" ); } );
      }
      part.forEach( function( l, i ) { scale( files[i], l.scale ); } );
      if ( !File.exists( fixed ) )
      {
         if ( part[0].id != reference.id )
            throw new Error( "The reference light is missing" );
         if ( File.exists( fixed + ".new" ) )
            File.remove( fixed + ".new" );
         File.copyFile( fixed + ".new", files[0] );
         File.move( fixed + ".new", fixed );
      }
      align( fixed, files, registered, false );
      // Trailed stars are not taken for stars by default. Such lights get a second, more tolerant try.
      var missing = files.filter( function( f ) { return !File.exists( output( f, registered, "_r" ) ); } );
      if ( missing.length )
         align( fixed, missing, registered, true );
      part.forEach( function( l, i )
      {
         var made = output( files[i], registered, "_r" ), target = registered + "/" + l.id + ".xisf";
         if ( File.exists( made ) )
         {
            if ( File.exists( target ) )
               File.remove( target );
            File.move( made, target );
         }
         else
            failed.push( l.id );
         if ( File.exists( files[i] ) )
            File.remove( files[i] );
      } );
      report( step, done += part.length, total );
   } );
   state.result.failed = failed;
}

function stack()
{
   var spec = job.stack, files = spec.lights.map( function( l ) { return job.work + "/registered/" + l.id + ".xisf"; } );
   report( "Stacking " + files.length + " lights" );
   var P = integration( files );
   if ( files.length >= 15 )
      P.rejection = ImageIntegration.Rejection_ESD;
   // Also rejects the dim edges of satellite and airplane trails, which are no outliers pixel by pixel.
   P.largeScaleClipHigh = true;
   P.largeScaleClipHighProtectedLayers = 2;
   P.largeScaleClipHighGrowth = 4;
   P.normalization = ImageIntegration.Additive; // brightness was matched by the stars before
   P.rejectionNormalization = ImageIntegration.Scale;
   P.weightMode = ImageIntegration.KeywordWeight;
   // One weight per light, for color images one per light and channel.
   P.csvWeights = spec.lights.map( function( l ) { var w = l.weight.toFixed( 8 ); return job.cfa ? w + "," + w + "," + w : w; } ).join( "," );
   P.minWeight = 0;
   run( P, "Stacking" );
   state.result.weights = P.imageData.map( function( row ) { return job.cfa ? [ Number( row[0] ), Number( row[1] ), Number( row[2] ) ] : Number( row[0] ); } );
   var pixels = Number( P.totalPixels ) || 1; // 64-bit counts are BigInt values, which JSON cannot hold
   state.result.rejected = [ Number( P.totalRejectedLowRK ) / pixels, Number( P.totalRejectedHighRK ) / pixels ];
   saveIntegration( P, spec.output );
}

/* PixInsight's own messages explain most failures; AstroVault shows the end of this file. */
Console.beginLog();
try
{
   report( "Starting" );
   if ( job.prepare )
      prepare();
   if ( job.stack )
      stack();
   state.finished = true;
}
catch ( error )
{
   state.error = String( error.message || error );
}
try { File.writeFile( job.status + ".log", Console.endLog() ); } catch ( error ) {}
report( "", state.done, state.total );
